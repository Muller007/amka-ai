"""Transactional identity, notice history, session revocation and membership commands."""

import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, text

from amka.application.identity import (
    AI_PURPOSE,
    PURPOSE,
    WHATSAPP_PURPOSE,
    AuthenticationRequired,
    ConsentRequired,
    EnrollmentClosed,
    EnrollmentRequired,
)
from amka.application.ports import Conflict, Forbidden, NotFound
from amka.infrastructure.database.ledger import _audit, _membership_query
from amka.infrastructure.database.models import (
    AuthIdentity,
    AuthSession,
    Business,
    BusinessCreation,
    BusinessInvitation,
    ConsentRecord,
    IdentityAuditEvent,
    Membership,
    User,
)


@dataclass(frozen=True)
class ActorSession:
    user_id: UUID
    session_id: UUID


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def audit(session, user_id, action, resource_id, correlation_id):
    session.add(
        IdentityAuditEvent(
            user_id=user_id,
            action=action,
            resource_id=resource_id,
            correlation_id=correlation_id,
        )
    )


def consent_view(record):
    return {
        "id": record.id,
        "purpose": record.purpose,
        "notice_version": record.notice_version,
        "captured_at": record.captured_at,
        "withdrawn_at": record.withdrawn_at,
    }


def business_view(business, role):
    return {
        "id": business.id,
        "display_name": business.display_name,
        "business_type": business.business_type,
        "currency": business.base_currency,
        "timezone": business.timezone,
        "role": role,
    }


def _owner(session, actor, business_id):
    row = session.execute(
        _membership_query(actor)
        .where(Business.id == business_id)
        .with_for_update(of=(Business, Membership, User))
    ).one_or_none()
    if row is None:
        raise NotFound()
    if row.role != "owner":
        raise Forbidden()
    return row[0]


class PostgresIdentity:
    def __init__(self, sessions, policy, *, clock=None):
        self.sessions = sessions
        self.policy = policy
        self.clock = clock or (lambda: datetime.now(UTC))

    def _identity(self, session, principal):
        return session.scalar(
            select(AuthIdentity)
            .where(
                AuthIdentity.issuer == principal.issuer,
                AuthIdentity.subject == principal.subject,
            )
            .with_for_update()
        )

    def _active_consent(self, session, actor, purpose):
        return session.scalar(
            select(ConsentRecord).where(
                ConsentRecord.user_id == actor,
                ConsentRecord.purpose == purpose,
                ConsentRecord.notice_version == self.policy.version,
                ConsentRecord.withdrawn_at.is_(None),
            )
        )

    def _current_notice(self, session, actor):
        return self._active_consent(session, actor, PURPOSE)

    def _assert_version(self, command):
        if (
            command.notice_version != self.policy.version
            or command.acknowledged is not True
        ):
            raise Conflict("Review and acknowledge the current privacy notice.")

    def _acknowledge(self, session, actor, command, correlation):
        self._assert_version(command)
        record = self._current_notice(session, actor)
        if record is None:
            record = ConsentRecord(
                user_id=actor,
                purpose=PURPOSE,
                notice_version=self.policy.version,
                captured_at=self.clock(),
            )
            session.add(record)
            session.flush()
            audit(session, actor, "notice.acknowledged", record.id, correlation)
        return record

    def _session(self, session, identity, principal, correlation):
        # The locked auth identity serializes session creation and logout for this subject.
        if identity.revoked_at is not None:
            raise AuthenticationRequired()
        user = session.scalar(
            select(User).where(User.id == identity.user_id).with_for_update()
        )
        if user is None or user.status != "active":
            raise AuthenticationRequired()
        now = self.clock()
        reference = digest(principal.session_ref)
        item = session.scalar(
            select(AuthSession)
            .where(
                AuthSession.identity_id == identity.id,
                AuthSession.session_hash == reference,
            )
            .with_for_update()
        )
        if item is None:
            item = AuthSession(
                identity_id=identity.id,
                session_hash=reference,
                created_at=now,
                last_seen_at=now,
            )
            session.add(item)
            session.flush()
            audit(session, user.id, "session.started", item.id, correlation)
        elif (
            item.revoked_at is not None
            or now >= item.created_at + timedelta(hours=24)
            or now >= item.last_seen_at + timedelta(minutes=30)
        ):
            raise AuthenticationRequired()
        else:
            item.last_seen_at = now
        return ActorSession(user.id, item.id)

    def enroll(self, principal, command, correlation):
        self._assert_version(command)
        if not self.policy.enrollment_enabled:
            raise EnrollmentClosed()
        with self.sessions.begin() as session:
            # Advisory transaction lock avoids orphan users in concurrent first enrollment.
            key = int(
                digest(json.dumps([principal.issuer, principal.subject]))[:16], 16
            )
            if key >= 2**63:
                key -= 2**64
            session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})
            identity = self._identity(session, principal)
            if identity is None:
                user = User(preferred_locale=command.preferred_locale)
                session.add(user)
                session.flush()
                identity = AuthIdentity(
                    issuer=principal.issuer, subject=principal.subject, user_id=user.id
                )
                session.add(identity)
                session.flush()
                audit(session, user.id, "identity.enrolled", identity.id, correlation)
            actor = self._session(session, identity, principal, correlation)
            self._acknowledge(session, actor.user_id, command, correlation)
            return {"user_id": actor.user_id, "notice_version": self.policy.version}

    def resolve(self, principal, correlation, *, require_notice=True):
        with self.sessions.begin() as session:
            identity = self._identity(session, principal)
            if identity is None:
                raise EnrollmentRequired()
            actor = self._session(session, identity, principal, correlation)
            if require_notice and self._current_notice(session, actor.user_id) is None:
                raise ConsentRequired()
            return actor

    def consents(self, principal, correlation):
        with self.sessions.begin() as session:
            identity = self._identity(session, principal)
            if identity is None:
                raise EnrollmentRequired()
            actor = self._session(session, identity, principal, correlation)
            rows = session.scalars(
                select(ConsentRecord)
                .where(ConsentRecord.user_id == actor.user_id)
                .order_by(ConsentRecord.captured_at.desc(), ConsentRecord.id)
            )
            return [consent_view(row) for row in rows]

    def acknowledge(self, principal, command, correlation):
        with self.sessions.begin() as session:
            identity = self._identity(session, principal)
            if identity is None:
                raise EnrollmentRequired()
            actor = self._session(session, identity, principal, correlation)
            return consent_view(
                self._acknowledge(session, actor.user_id, command, correlation)
            )

    def grant_whatsapp_consent(self, principal, command, correlation):
        return self._grant_optional_consent(
            principal,
            command,
            correlation,
            WHATSAPP_PURPOSE,
            self.policy.whatsapp_opt_in_enabled,
            "whatsapp",
        )

    def grant_ai_consent(self, principal, command, correlation):
        return self._grant_optional_consent(
            principal,
            command,
            correlation,
            AI_PURPOSE,
            self.policy.ai_opt_in_enabled,
            "ai",
        )

    def _grant_optional_consent(
        self, principal, command, correlation, purpose, enabled, label
    ):
        if not enabled:
            raise EnrollmentClosed()
        if (
            command.notice_version != self.policy.version
            or command.consented is not True
        ):
            raise Conflict(
                "Review the current optional processing notice before opting in."
            )
        with self.sessions.begin() as session:
            identity = self._identity(session, principal)
            if identity is None:
                raise EnrollmentRequired()
            actor = self._session(session, identity, principal, correlation)
            if self._current_notice(session, actor.user_id) is None:
                raise ConsentRequired()
            row = self._active_consent(session, actor.user_id, purpose)
            if row is None:
                row = ConsentRecord(
                    user_id=actor.user_id,
                    purpose=purpose,
                    notice_version=self.policy.version,
                    captured_at=self.clock(),
                )
                session.add(row)
                session.flush()
                audit(
                    session,
                    actor.user_id,
                    f"{label}.consent_granted",
                    row.id,
                    correlation,
                )
            return consent_view(row)

    def withdraw(self, principal, record_id, correlation):
        with self.sessions.begin() as session:
            identity = self._identity(session, principal)
            if identity is None:
                raise EnrollmentRequired()
            actor = self._session(session, identity, principal, correlation)
            row = session.scalar(
                select(ConsentRecord)
                .where(
                    ConsentRecord.id == record_id,
                    ConsentRecord.user_id == actor.user_id,
                )
                .with_for_update()
            )
            if row is None:
                raise NotFound()
            if row.withdrawn_at is None:
                row.withdrawn_at = self.clock()
                action = {
                    WHATSAPP_PURPOSE: "whatsapp.consent_withdrawn",
                    AI_PURPOSE: "ai.consent_withdrawn",
                }.get(row.purpose, "notice.withdrawn")
                audit(session, actor.user_id, action, row.id, correlation)
            return consent_view(row)

    def logout(self, principal, correlation):
        with self.sessions.begin() as session:
            identity = self._identity(session, principal)
            if identity is None:
                raise EnrollmentRequired()
            actor = self._session(session, identity, principal, correlation)
            row = session.get(AuthSession, actor.session_id)
            row.revoked_at = self.clock()
            audit(session, actor.user_id, "session.revoked", row.id, correlation)
            return {"status": "revoked"}

    def create_business(self, actor, command, key, correlation):
        fingerprint = digest(command.model_dump_json())
        with self.sessions.begin() as session:
            user = session.scalar(
                select(User)
                .where(User.id == actor, User.status == "active")
                .with_for_update()
            )
            if user is None or self._current_notice(session, actor) is None:
                raise ConsentRequired()
            request = session.get(BusinessCreation, (actor, key))
            if request is not None:
                if request.payload_hash != fingerprint:
                    raise Conflict(
                        "Idempotency key was already used for different input."
                    )
                business = _owner(session, actor, request.business_id)
                return business_view(business, "owner")
            business = Business(
                display_name=command.display_name, business_type=command.business_type
            )
            session.add(business)
            session.flush()
            session.add_all(
                [
                    Membership(business_id=business.id, user_id=actor, role="owner"),
                    BusinessCreation(
                        user_id=actor,
                        request_id=key,
                        business_id=business.id,
                        payload_hash=fingerprint,
                    ),
                ]
            )
            _audit(
                session,
                business.id,
                actor,
                "business.created",
                business.id,
                correlation,
            )
            return business_view(business, "owner")

    def update_business(self, actor, business_id, command, correlation):
        with self.sessions.begin() as session:
            business = _owner(session, actor, business_id)
            business.display_name = command.display_name
            business.business_type = command.business_type
            _audit(
                session,
                business_id,
                actor,
                "business.updated",
                business_id,
                correlation,
            )
            return business_view(business, "owner")

    def members(self, actor, business_id):
        with self.sessions.begin() as session:
            _owner(session, actor, business_id)
            rows = session.scalars(
                select(Membership)
                .where(Membership.business_id == business_id)
                .order_by(Membership.created_at, Membership.user_id)
            )
            return [
                {"user_id": row.user_id, "role": row.role, "status": row.status}
                for row in rows
            ]

    def invite(self, actor, business_id, command, correlation):
        with self.sessions.begin() as session:
            _owner(session, actor, business_id)
            target = session.get(User, command.recipient_id)
            if target is None or target.status != "active":
                raise NotFound()
            member = session.get(Membership, (business_id, target.id))
            if member and (member.status == "active" or member.role == "owner"):
                raise Conflict("Recipient is already a member or cannot be invited.")
            token = secrets.token_urlsafe(32)
            now = self.clock()
            # Replacing an invitation invalidates older unused invitations for this recipient.
            for previous in session.scalars(
                select(BusinessInvitation)
                .where(
                    BusinessInvitation.business_id == business_id,
                    BusinessInvitation.recipient_id == target.id,
                    BusinessInvitation.redeemed_at.is_(None),
                    BusinessInvitation.revoked_at.is_(None),
                )
                .with_for_update()
            ):
                previous.revoked_at = now
            invitation = BusinessInvitation(
                business_id=business_id,
                created_by=actor,
                recipient_id=target.id,
                role=command.role,
                token_hash=digest(token),
                created_at=now,
                expires_at=now + timedelta(hours=24),
            )
            session.add(invitation)
            session.flush()
            _audit(
                session,
                business_id,
                actor,
                "membership.invited",
                invitation.id,
                correlation,
            )
            return {
                "id": invitation.id,
                "token": token,
                "expires_at": invitation.expires_at,
                "role": invitation.role,
            }

    def redeem(self, actor, command, correlation):
        with self.sessions.begin() as session:
            # First find a recipient-bound invitation; then lock business before invitation/membership.
            invitation_id = session.execute(
                select(BusinessInvitation.id, BusinessInvitation.business_id).where(
                    BusinessInvitation.token_hash == digest(command.token),
                    BusinessInvitation.recipient_id == actor,
                )
            ).one_or_none()
            if invitation_id is None:
                raise NotFound()
            business = session.scalar(
                select(Business)
                .where(
                    Business.id == invitation_id.business_id,
                    Business.status == "active",
                )
                .with_for_update()
            )
            invitation = session.scalar(
                select(BusinessInvitation)
                .where(BusinessInvitation.id == invitation_id.id)
                .with_for_update()
            )
            user = session.scalar(
                select(User)
                .where(User.id == actor, User.status == "active")
                .with_for_update()
            )
            if (
                business is None
                or user is None
                or invitation is None
                or invitation.revoked_at is not None
                or invitation.redeemed_at is not None
                or self.clock() >= invitation.expires_at
                or self._current_notice(session, actor) is None
            ):
                raise NotFound()
            creator = session.get(Membership, (business.id, invitation.created_by))
            if (
                creator is None
                or creator.status != "active"
                or creator.role != "owner"
                or session.get(User, invitation.created_by).status != "active"
            ):
                raise NotFound()
            member = session.get(Membership, (business.id, actor))
            if member is None:
                session.add(
                    Membership(
                        business_id=business.id, user_id=actor, role=invitation.role
                    )
                )
            elif member.status == "disabled" and member.role != "owner":
                member.role = invitation.role
                member.status = "active"
            else:
                raise Conflict("Membership already exists.")
            invitation.redeemed_by = actor
            invitation.redeemed_at = self.clock()
            _audit(
                session,
                business.id,
                actor,
                "membership.joined",
                invitation.id,
                correlation,
            )
            return business_view(business, invitation.role)

    def revoke_invitation(self, actor, business_id, invite_id, correlation):
        with self.sessions.begin() as session:
            _owner(session, actor, business_id)
            item = session.scalar(
                select(BusinessInvitation)
                .where(
                    BusinessInvitation.id == invite_id,
                    BusinessInvitation.business_id == business_id,
                )
                .with_for_update()
            )
            if item is None:
                raise NotFound()
            if item.redeemed_at is not None:
                raise Conflict("Invitation has already been redeemed.")
            if item.revoked_at is None:
                item.revoked_at = self.clock()
                _audit(
                    session,
                    business_id,
                    actor,
                    "invitation.revoked",
                    item.id,
                    correlation,
                )
            return {"status": "revoked"}

    def change_role(self, actor, business_id, member_id, command, correlation):
        with self.sessions.begin() as session:
            _owner(session, actor, business_id)
            member = session.get(Membership, (business_id, member_id))
            if member is None or member.status != "active":
                raise NotFound()
            if member.role == "owner":
                raise Forbidden()
            if member.role != command.role:
                member.role = command.role
                _audit(
                    session,
                    business_id,
                    actor,
                    "membership.role_changed",
                    member_id,
                    correlation,
                )
            return {
                "user_id": member.user_id,
                "role": member.role,
                "status": member.status,
            }

    def disable_member(self, actor, business_id, member_id, correlation):
        with self.sessions.begin() as session:
            _owner(session, actor, business_id)
            member = session.get(Membership, (business_id, member_id))
            if member is None:
                raise NotFound()
            if member.role == "owner":
                raise Forbidden()
            if member.status == "active":
                member.status = "disabled"
                _audit(
                    session,
                    business_id,
                    actor,
                    "membership.disabled",
                    member_id,
                    correlation,
                )
            # Also revoke any pending invitations so removed members cannot regain access.
            for item in session.scalars(
                select(BusinessInvitation)
                .where(
                    BusinessInvitation.business_id == business_id,
                    BusinessInvitation.recipient_id == member_id,
                    BusinessInvitation.redeemed_at.is_(None),
                    BusinessInvitation.revoked_at.is_(None),
                )
                .with_for_update()
            ):
                item.revoked_at = self.clock()
            return {"status": "disabled"}
