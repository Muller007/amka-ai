"""Durable, consent-scoped WhatsApp ingress. No LLM, payments or ledger writes."""

import re
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from sqlalchemy import func, or_, select, text
from sqlalchemy.dialects.postgresql import insert

from amka.application.identity import PURPOSE, WHATSAPP_PURPOSE, ConsentRequired
from amka.application.messaging import (
    MessageWork,
    MessagingRateLimited,
    MessagingUnavailable,
)
from amka.application.ports import NotFound
from amka.infrastructure.database.identity import audit, digest
from amka.infrastructure.database.models import (
    AuthIdentity,
    AuthSession,
    Business,
    ConsentRecord,
    InboundMessage,
    InboundPayload,
    Membership,
    MessagingIdentity,
    User,
    WhatsAppLinkChallenge,
)
from amka.infrastructure.messaging.payloads import PayloadCipher

LINK_TTL = timedelta(minutes=10)
LINK_VALIDITY = timedelta(days=90)
PAYLOAD_TTL = timedelta(hours=24)
LEASE_TTL = timedelta(seconds=60)
MAX_ATTEMPTS = 3
MAX_PENDING_PER_USER = 50
MAX_PENDING_TOTAL = 10000
LINK = re.compile(r"LINK ([A-Za-z0-9_-]{43})", re.IGNORECASE)


class PostgresMessaging:
    def __init__(self, sessions, policy, gateway=None, *, clock=None):
        self.sessions = sessions
        self.policy = policy
        self.gateway = gateway
        self.clock = clock or (lambda: datetime.now(UTC))
        self.cipher = (
            PayloadCipher(gateway.settings.payload_key, gateway.settings.payload_key_id)
            if gateway is not None
            else None
        )

    @property
    def enabled(self):
        return self.gateway is not None and self.policy.whatsapp_opt_in_enabled

    def require_enabled(self):
        if not self.enabled:
            raise MessagingUnavailable()

    def _lock_user(self, session, user_id):
        return session.scalar(select(User).where(User.id == user_id).with_for_update())

    def _consents(self, session, user_id):
        if not self.enabled:
            return None
        rows = session.scalars(
            select(ConsentRecord).where(
                ConsentRecord.user_id == user_id,
                ConsentRecord.notice_version == self.policy.version,
                ConsentRecord.purpose.in_((PURPOSE, WHATSAPP_PURPOSE)),
                ConsentRecord.withdrawn_at.is_(None),
            )
        ).all()
        purposes = {row.purpose: row.id for row in rows}
        if PURPOSE not in purposes or WHATSAPP_PURPOSE not in purposes:
            return None
        return purposes[PURPOSE], purposes[WHATSAPP_PURPOSE]

    def _membership(self, session, user_id, business_id):
        return session.scalar(
            select(Membership)
            .join(Business, Business.id == Membership.business_id)
            .where(
                Membership.user_id == user_id,
                Membership.business_id == business_id,
                Membership.status == "active",
                Business.status == "active",
            )
            .with_for_update(read=True, of=(Membership, Business))
        )

    def _session_valid(self, session, user_id, session_id, now):
        row = session.execute(
            select(AuthSession, AuthIdentity)
            .join(AuthIdentity, AuthIdentity.id == AuthSession.identity_id)
            .where(AuthSession.id == session_id, AuthIdentity.user_id == user_id)
        ).one_or_none()
        if row is None:
            return False
        auth_session, identity = row
        return (
            identity.revoked_at is None
            and auth_session.revoked_at is None
            and now < auth_session.created_at + timedelta(hours=24)
            and now < auth_session.last_seen_at + timedelta(minutes=30)
        )

    def _invalidate_challenges(self, session, user_id, now, subject_hash=None):
        q = select(WhatsAppLinkChallenge).where(
            WhatsAppLinkChallenge.user_id == user_id,
            WhatsAppLinkChallenge.completed_at.is_(None),
            WhatsAppLinkChallenge.invalidated_at.is_(None),
        )
        if subject_hash is not None:
            q = q.where(WhatsAppLinkChallenge.subject_hash == subject_hash)
        for row in session.scalars(q.with_for_update()):
            row.invalidated_at = now

    def begin_link(self, actor, command, correlation):
        self.require_enabled()
        target = self.gateway.subject_hash(command.phone)
        now = self.clock()
        with self.sessions.begin() as session:
            user = self._lock_user(session, actor.user_id)
            now = self.clock()
            if user is None or user.status != "active":
                raise NotFound()
            consents = self._consents(session, user.id)
            if consents is None:
                raise ConsentRequired()
            if not self._session_valid(session, user.id, actor.session_id, now):
                raise NotFound()
            membership = self._membership(session, user.id, command.business_id)
            if membership is None:
                raise NotFound()
            recent = session.scalar(
                select(func.count())
                .select_from(WhatsAppLinkChallenge)
                .where(
                    WhatsAppLinkChallenge.user_id == user.id,
                    WhatsAppLinkChallenge.created_at > now - timedelta(hours=1),
                )
            )
            last = session.scalar(
                select(func.max(WhatsAppLinkChallenge.created_at)).where(
                    WhatsAppLinkChallenge.user_id == user.id
                )
            )
            if recent >= 5 or (last is not None and last > now - timedelta(seconds=30)):
                raise MessagingRateLimited()
            # No phone lookup result is exposed to the web caller. Ownership is checked
            # only after proof of possession, preventing a phone-number account oracle.
            self._invalidate_challenges(session, user.id, now)
            code = secrets.token_urlsafe(32)
            row = WhatsAppLinkChallenge(
                user_id=user.id,
                session_id=actor.session_id,
                business_id=command.business_id,
                notice_id=consents[0],
                consent_id=consents[1],
                membership_generation=membership.access_generation,
                subject_hash=target,
                code_hash=digest(code),
                created_at=now,
                expires_at=now + LINK_TTL,
            )
            session.add(row)
            session.flush()
            audit(session, user.id, "whatsapp.link_started", row.id, correlation)
            return {
                "challenge_id": row.id,
                "command": f"LINK {code}",
                "receiver": self.gateway.settings.receiver.removeprefix("whatsapp:"),
                "expires_at": row.expires_at,
            }

    def challenge(self, user_id, challenge_id):
        with self.sessions.begin() as session:
            row = session.scalar(
                select(WhatsAppLinkChallenge).where(
                    WhatsAppLinkChallenge.id == challenge_id,
                    WhatsAppLinkChallenge.user_id == user_id,
                )
            )
            if row is None:
                raise NotFound()
            state = (
                "verified"
                if row.completed_at
                else "cancelled"
                if row.invalidated_at
                else "expired"
                if self.clock() >= row.expires_at
                else "pending"
            )
            link_id = None
            if row.completed_at:
                link_id = session.scalar(
                    select(MessagingIdentity.id).where(
                        MessagingIdentity.provider == "twilio",
                        MessagingIdentity.user_id == user_id,
                        MessagingIdentity.provider_subject_hash == row.subject_hash,
                    )
                )
            return {
                "id": row.id,
                "state": state,
                "expires_at": row.expires_at,
                "channel_id": link_id,
            }

    def _valid_link(self, session, user, link, now):
        if (
            user is None
            or user.status != "active"
            or link is None
            or link.revoked_at is not None
            or link.verified_at is None
            or now >= link.verified_at + LINK_VALIDITY
            or link.link_generation is None
            or link.selected_business_id is None
        ):
            return False
        if (
            self._consents(session, user.id)
            != (link.link_notice_id, link.link_consent_id)
            or link.link_notice_id is None
            or link.link_consent_id is None
        ):
            return False
        member = self._membership(session, user.id, link.selected_business_id)
        return (
            member is not None
            and member.access_generation == link.link_membership_generation
        )

    def channels(self, user_id):
        with self.sessions.begin() as session:
            user = self._lock_user(session, user_id)
            rows = session.scalars(
                select(MessagingIdentity)
                .where(
                    MessagingIdentity.user_id == user_id,
                    MessagingIdentity.provider == "twilio",
                )
                .order_by(MessagingIdentity.id)
            ).all()
            return [
                {
                    "id": row.id,
                    "provider": row.provider,
                    "verified_at": row.verified_at,
                    "revoked_at": row.revoked_at,
                    "business_id": row.selected_business_id,
                    "active": self._valid_link(session, user, row, self.clock()),
                }
                for row in rows
            ]

    def select_business(self, user_id, link_id, business_id, correlation):
        self.require_enabled()
        with self.sessions.begin() as session:
            user = self._lock_user(session, user_id)
            row = session.scalar(
                select(MessagingIdentity)
                .where(
                    MessagingIdentity.id == link_id,
                    MessagingIdentity.user_id == user_id,
                    MessagingIdentity.provider == "twilio",
                )
                .with_for_update()
            )
            now = self.clock()
            # An old link must still be valid; removed/changed roles require fresh proof.
            if not self._valid_link(session, user, row, now):
                raise NotFound()
            membership = self._membership(session, user_id, business_id)
            if membership is None:
                raise NotFound()
            if row.selected_business_id != business_id:
                row.selected_business_id = business_id
                row.link_membership_generation = membership.access_generation
                row.link_generation = (
                    uuid4()
                )  # invalidate work tied to the previous selection
                self._invalidate_challenges(session, user_id, now)
                audit(
                    session, user_id, "whatsapp.business_changed", row.id, correlation
                )
            return {"id": row.id, "business_id": business_id, "active": True}

    def unlink(self, user_id, link_id, correlation):
        # Revocation stays available even when ingress/opt-in is disabled or withdrawn.
        with self.sessions.begin() as session:
            self._lock_user(session, user_id)
            row = session.scalar(
                select(MessagingIdentity)
                .where(
                    MessagingIdentity.id == link_id,
                    MessagingIdentity.user_id == user_id,
                    MessagingIdentity.provider == "twilio",
                )
                .with_for_update()
            )
            if row is None:
                raise NotFound()
            now = self.clock()
            self._invalidate_challenges(
                session, user_id, now, row.provider_subject_hash
            )
            if row.revoked_at is None:
                row.revoked_at = now
                row.link_generation = uuid4()
                row.selected_business_id = None
                audit(session, user_id, "whatsapp.unlinked", row.id, correlation)
            return {"status": "unlinked"}

    def _accept_link(self, session, inbound, code, event, now):
        # High-entropy code is scoped to the intended number and enrollment session.
        candidate = session.scalar(
            select(WhatsAppLinkChallenge).where(
                WhatsAppLinkChallenge.code_hash == digest(code),
                WhatsAppLinkChallenge.subject_hash == inbound.subject_hash,
            )
        )
        if candidate is None:
            return "link_rejected"
        user = self._lock_user(session, candidate.user_id)
        # Serialize proof for the same subject, including different user's concurrent challenges.
        key = int(inbound.subject_hash[:16], 16)
        if key >= 2**63:
            key -= 2**64
        session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})
        row = session.scalar(
            select(WhatsAppLinkChallenge)
            .where(WhatsAppLinkChallenge.id == candidate.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        now = self.clock()
        membership = self._membership(session, candidate.user_id, row.business_id)
        if (
            user is None
            or user.status != "active"
            or row.completed_at is not None
            or row.invalidated_at is not None
            or now >= row.expires_at
            or self._consents(session, user.id) != (row.notice_id, row.consent_id)
            or not self._session_valid(session, user.id, row.session_id, now)
            or membership is None
            or membership.access_generation != row.membership_generation
        ):
            return "link_rejected"
        link = session.scalar(
            select(MessagingIdentity)
            .where(
                MessagingIdentity.provider == inbound.provider,
                MessagingIdentity.provider_subject_hash == inbound.subject_hash,
            )
            .with_for_update()
        )
        if link is not None and link.user_id != user.id:
            row.invalidated_at = now
            return "link_rejected"
        if link is None:
            link = MessagingIdentity(
                provider=inbound.provider,
                provider_subject_hash=inbound.subject_hash,
                user_id=user.id,
            )
            session.add(link)
        link.verified_at = now
        link.revoked_at = None
        link.link_generation = uuid4()
        link.link_notice_id, link.link_consent_id = row.notice_id, row.consent_id
        link.selected_business_id = row.business_id
        link.link_membership_generation = membership.access_generation
        row.completed_at = now
        session.flush()
        event.identity_id = link.id
        audit(session, user.id, "whatsapp.link_verified", link.id, event.correlation_id)
        return "link_verified"

    def accept(self, inbound, correlation):
        """Commit the idempotency marker plus proof or encrypted queue item atomically."""
        self.require_enabled()
        if inbound.provider != self.gateway.provider:
            raise MessagingUnavailable()
        now = self.clock()
        with self.sessions.begin() as session:
            session.execute(text("SET LOCAL lock_timeout = '2s'"))
            session.execute(text("SET LOCAL statement_timeout = '5s'"))
            event_id = session.scalar(
                insert(InboundMessage)
                .values(
                    id=uuid4(),
                    provider=inbound.provider,
                    provider_event_id=inbound.event_id,
                    received_at=now,
                    correlation_id=correlation,
                    state="received",
                )
                .on_conflict_do_nothing(
                    index_elements=["provider", "provider_event_id"]
                )
                .returning(InboundMessage.id)
            )
            if event_id is None:
                return "duplicate"
            event = session.get(InboundMessage, event_id)
            event.state = "processed"
            if not inbound.supported_text:
                event.disposition = "unsupported"
                return event.disposition
            body = inbound.body.strip()
            link_command = LINK.fullmatch(body)
            if link_command:
                event.disposition = self._accept_link(
                    session, inbound, link_command.group(1), event, now
                )
                return event.disposition
            # Never enqueue malformed control commands or their credentials as financial text.
            if re.match(r"LINK(?:\s|$)", body, re.IGNORECASE):
                event.disposition = "link_rejected"
                return event.disposition
            candidate = session.scalar(
                select(MessagingIdentity).where(
                    MessagingIdentity.provider == inbound.provider,
                    MessagingIdentity.provider_subject_hash == inbound.subject_hash,
                )
            )
            if candidate is None:
                event.disposition = "unlinked"
                return event.disposition
            user = self._lock_user(session, candidate.user_id)
            link = session.scalar(
                select(MessagingIdentity)
                .where(MessagingIdentity.id == candidate.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            now = self.clock()
            if not self._valid_link(session, user, link, now):
                event.disposition = "not_authorized"
                return event.disposition
            # Per-user lock makes the user cap exact; global cap is a soft backpressure guard.
            pending = session.scalar(
                select(func.count())
                .select_from(InboundPayload)
                .where(
                    InboundPayload.user_id == user.id, InboundPayload.expires_at > now
                )
            )
            total = session.scalar(select(func.count()).select_from(InboundPayload))
            if pending >= MAX_PENDING_PER_USER or total >= MAX_PENDING_TOTAL:
                raise MessagingUnavailable()  # rollback marker; provider can retry
            payload = InboundPayload(
                message_id=event.id,
                identity_id=link.id,
                generation=link.link_generation,
                user_id=user.id,
                business_id=link.selected_business_id,
                notice_id=link.link_notice_id,
                consent_id=link.link_consent_id,
                key_id=self.cipher.key_id,
                expires_at=now + PAYLOAD_TTL,
                available_at=now,
                attempts=0,
                ciphertext=b"",
            )
            payload.ciphertext = self.cipher.encrypt(inbound.body, self._aad(payload))
            session.add(payload)
            event.identity_id = link.id
            event.state = "received"
            event.disposition = "queued"
            return event.disposition

    @staticmethod
    def _aad(row):
        return PayloadCipher.associated_data(
            row.message_id,
            row.identity_id,
            row.generation,
            row.business_id,
            row.notice_id,
            row.consent_id,
        )

    def _work_authorized(self, session, row, now):
        user = self._lock_user(session, row.user_id)
        link = session.scalar(
            select(MessagingIdentity)
            .where(MessagingIdentity.id == row.identity_id)
            .with_for_update()
        )
        return (
            link is not None
            and link.user_id == row.user_id
            and link.link_generation == row.generation
            and link.selected_business_id == row.business_id
            and (link.link_notice_id, link.link_consent_id)
            == (row.notice_id, row.consent_id)
            and self._valid_link(session, user, link, now)
        )

    def _discard(self, session, row, disposition, *, failed=False):
        event = session.get(InboundMessage, row.message_id)
        event.state = "failed" if failed else "processed"
        event.disposition = disposition
        session.delete(row)

    def claim(self):
        """Only trusted in-process workers use this port; there is no HTTP plaintext endpoint."""
        self.require_enabled()
        now = self.clock()
        with self.sessions.begin() as session:
            # Bounded scans; multiple workers skip locked work instead of duplicating it.
            rows = session.scalars(
                select(InboundPayload)
                .where(
                    InboundPayload.available_at <= now,
                    InboundPayload.expires_at > now,
                    or_(
                        InboundPayload.leased_until.is_(None),
                        InboundPayload.leased_until <= now,
                    ),
                )
                .order_by(InboundPayload.available_at, InboundPayload.message_id)
                .limit(20)
                .with_for_update(skip_locked=True)
            ).all()
            for row in rows:
                now = self.clock()
                if row.expires_at <= now:
                    self._discard(session, row, "expired")
                    continue
                if not self._work_authorized(session, row, now):
                    self._discard(session, row, "not_authorized")
                    continue
                if row.attempts >= MAX_ATTEMPTS:
                    self._discard(session, row, "retry_exhausted", failed=True)
                    continue
                if row.key_id != self.cipher.key_id:
                    # Missing old key is an operator error, not a reason to expose/drop text.
                    raise MessagingUnavailable()
                try:
                    body = self.cipher.decrypt(row.ciphertext, self._aad(row))
                except (InvalidTag, UnicodeError, ValueError):
                    self._discard(session, row, "invalid_ciphertext", failed=True)
                    continue
                row.attempts += 1
                row.lease_id = uuid4()
                row.leased_until = min(now + LEASE_TTL, row.expires_at)
                event = session.get(InboundMessage, row.message_id)
                event.state = "processing"
                return MessageWork(
                    row.message_id,
                    row.lease_id,
                    row.user_id,
                    row.business_id,
                    body,
                    row.leased_until,
                    row.attempts,
                )
            return None

    def finish(self, message_id, lease_id, *, retry=False):
        """Finish a lease once. A stale worker cannot complete a subsequently re-leased item."""
        now = self.clock()
        with self.sessions.begin() as session:
            row = session.scalar(
                select(InboundPayload)
                .where(InboundPayload.message_id == message_id)
                .with_for_update()
            )
            if (
                row is None
                or row.lease_id != lease_id
                or row.leased_until is None
                or now >= row.leased_until
            ):
                return False
            if now >= row.expires_at:
                self._discard(session, row, "expired")
            elif not self._work_authorized(session, row, now):
                self._discard(session, row, "not_authorized")
            elif not retry:
                self._discard(session, row, "handled")
            elif row.attempts >= MAX_ATTEMPTS:
                self._discard(session, row, "retry_exhausted", failed=True)
            else:
                row.lease_id = None
                row.leased_until = None
                row.available_at = now + timedelta(
                    seconds=30 * (2 ** (row.attempts - 1))
                )
                event = session.get(InboundMessage, row.message_id)
                event.state = "received"
                event.disposition = "retry_wait"
            return True

    def purge_expired(self, limit=100):
        """Maintenance port; schedule before activation. Only tombstone metadata remains."""
        if not 1 <= limit <= 1000:
            raise ValueError("Maintenance batch must be 1-1000.")
        with self.sessions.begin() as session:
            rows = session.scalars(
                select(InboundPayload)
                .where(InboundPayload.expires_at <= self.clock())
                .order_by(InboundPayload.expires_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
            ).all()
            for row in rows:
                self._discard(session, row, "expired")
            return len(rows)
