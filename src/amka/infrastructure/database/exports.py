"""Private encrypted export queue. No signed public URL or external object store."""

import base64
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import delete, func, select, text

from amka.application.exports import (
    MAX_BYTES,
    MAX_ROWS,
    ExportLimited,
    ExportTooLarge,
    ExportUnavailable,
    render_csv,
    validate_period,
)
from amka.application.identity import PURPOSE, ConsentRequired
from amka.application.ports import Conflict, Forbidden, NotFound
from amka.domain.ledger import period_bounds
from amka.infrastructure.database.ledger import _audit, _effective_view
from amka.infrastructure.database.models import (
    Business,
    ConsentRecord,
    Membership,
    ReportExport,
    User,
)

EXPORT_TTL = timedelta(hours=1)
METADATA_TTL = timedelta(days=7)
MAX_PER_USER_DAY = 10
MAX_GLOBAL_DAY = 200
MAX_PENDING_PER_USER = 3
MAX_PENDING_GLOBAL = 50
QUOTA_LOCK = 682190041204  # distinct transaction-scoped advisory lock


@dataclass(frozen=True)
class ExportSettings:
    key: bytes = field(repr=False)

    def __post_init__(self):
        if len(self.key) != 32:
            raise ValueError("Export encryption requires 32 random bytes.")

    @classmethod
    def from_environment(cls):
        flag = os.getenv("AMKA_ENABLE_EXPORTS", "false")
        if flag not in ("true", "false"):
            raise ValueError("AMKA_ENABLE_EXPORTS must be true or false.")
        if flag == "false":
            return None
        encoded = os.getenv("AMKA_EXPORT_ENCRYPTION_KEY", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", encoded):
            raise ValueError("A canonical base64url export key is required.")
        key = base64.urlsafe_b64decode(encoded + "=")
        if base64.urlsafe_b64encode(key).decode().rstrip("=") != encoded:
            raise ValueError("A canonical base64url export key is required.")
        return cls(key)


def _aad(job):
    # Bind encrypted bytes to the immutable tenant, requester, request, scope and period.
    return (
        "amka-export-v1|"
        + "|".join(
            str(v)
            for v in (
                job.id,
                job.business_id,
                job.requester_id,
                job.request_key,
                job.membership_generation,
                job.notice_id,
                job.start,
                job.end,
            )
        )
    ).encode()


def _view(job, now):
    expired = job.expires_at <= now and job.state in ("pending", "ready")
    return {
        "id": job.id,
        "state": "expired" if expired else job.state,
        "start": job.start,
        "end": job.end,
        "created_at": job.created_at,
        "expires_at": job.expires_at,
        "generated_at": job.generated_at,
        "failure_code": job.failure_code,
    }


class PostgresExports:
    def __init__(self, sessions, policy, settings=None, *, clock=None):
        self.sessions = sessions
        self.policy = policy
        self.settings = settings
        self.clock = clock or (lambda: datetime.now(UTC))

    def require_enabled(self):
        if self.settings is None or self.policy is None:
            raise ExportUnavailable()

    def _scope(self, session, actor, business_id, *, write=False):
        result = session.execute(
            select(Business, Membership)
            .join(Membership, Membership.business_id == Business.id)
            .join(User, User.id == Membership.user_id)
            .where(
                Business.id == business_id,
                Membership.user_id == actor,
                Membership.status == "active",
                User.status == "active",
                Business.status == "active",
            )
            .with_for_update(read=not write, of=(Business, Membership, User))
        ).one_or_none()
        if result is None:
            raise NotFound()
        business, member = result
        if member.role != "owner":
            raise Forbidden()
        notice = session.scalar(
            select(ConsentRecord)
            .where(
                ConsentRecord.user_id == actor,
                ConsentRecord.purpose == PURPOSE,
                ConsentRecord.notice_version == self.policy.version,
                ConsentRecord.withdrawn_at.is_(None),
            )
            .with_for_update(read=True)
        )
        if notice is None:
            raise ConsentRequired()
        return business, member.access_generation, notice.id

    def _job(self, session, actor, business_id, job_id):
        job = session.scalar(
            select(ReportExport)
            .where(
                ReportExport.id == job_id,
                ReportExport.business_id == business_id,
                ReportExport.requester_id == actor,
            )
            .with_for_update()
        )
        if job is None:
            raise NotFound()
        _, generation, notice = self._scope(session, actor, business_id)
        if job.membership_generation != generation or job.notice_id != notice:
            raise NotFound()
        return job

    def create(self, actor, business_id, command, key, correlation):
        self.require_enabled()
        with self.sessions.begin() as session:
            # Serialize reservation across deployment, including duplicate keys and quotas.
            session.execute(
                text("SELECT pg_advisory_xact_lock(:key)"), {"key": QUOTA_LOCK}
            )
            business, generation, notice = self._scope(
                session, actor, business_id, write=True
            )
            now = self.clock()
            validate_period(command, now.astimezone(ZoneInfo(business.timezone)).date())
            existing = session.scalar(
                select(ReportExport).where(
                    ReportExport.business_id == business_id,
                    ReportExport.requester_id == actor,
                    ReportExport.request_key == key,
                )
            )
            if existing:
                if (
                    existing.membership_generation != generation
                    or existing.notice_id != notice
                ):
                    raise Conflict(
                        "Request scope changed. Create a new export request."
                    )
                if existing.start != command.start or existing.end != command.end:
                    raise Conflict(
                        "Request key already used for a different reporting period."
                    )
                return _view(existing, now)
            recent = ReportExport.created_at > now - timedelta(days=1)
            pending = (ReportExport.state == "pending", ReportExport.expires_at > now)
            for conditions, limit in (
                ((recent, ReportExport.requester_id == actor), MAX_PER_USER_DAY),
                ((recent,), MAX_GLOBAL_DAY),
                ((*pending, ReportExport.requester_id == actor), MAX_PENDING_PER_USER),
                (pending, MAX_PENDING_GLOBAL),
            ):
                if (
                    session.scalar(
                        select(func.count())
                        .select_from(ReportExport)
                        .where(*conditions)
                    )
                    >= limit
                ):
                    raise ExportLimited()
            job = ReportExport(
                business_id=business_id,
                requester_id=actor,
                request_key=key,
                membership_generation=generation,
                notice_id=notice,
                start=command.start,
                end=command.end,
                state="pending",
                created_at=now,
                expires_at=now + EXPORT_TTL,
            )
            session.add(job)
            session.flush()
            _audit(session, business_id, actor, "export.requested", job.id, correlation)
            return _view(job, now)

    def list(self, actor, business_id):
        self.require_enabled()
        with self.sessions.begin() as session:
            _, generation, notice = self._scope(session, actor, business_id)
            rows = session.scalars(
                select(ReportExport)
                .where(
                    ReportExport.business_id == business_id,
                    ReportExport.requester_id == actor,
                    ReportExport.membership_generation == generation,
                    ReportExport.notice_id == notice,
                )
                .order_by(ReportExport.created_at.desc(), ReportExport.id)
                .limit(50)
            ).all()
            return [_view(row, self.clock()) for row in rows]

    def status(self, actor, business_id, job_id):
        self.require_enabled()
        with self.sessions.begin() as session:
            return _view(self._job(session, actor, business_id, job_id), self.clock())

    def cancel(self, actor, business_id, job_id, correlation):
        self.require_enabled()
        with self.sessions.begin() as session:
            job = self._job(session, actor, business_id, job_id)
            now = self.clock()
            if job.state in ("pending", "ready"):
                job.state = "expired" if job.expires_at <= now else "cancelled"
                job.payload = None
                _audit(
                    session, business_id, actor, "export.cancelled", job.id, correlation
                )
            return _view(job, now)

    def download(self, actor, business_id, job_id, correlation):
        self.require_enabled()
        with self.sessions.begin() as session:
            job = self._job(session, actor, business_id, job_id)
            if job.state != "ready" or job.expires_at <= self.clock():
                raise Conflict(
                    "The export is not available. Request a new export if needed."
                )
            try:
                blob = job.payload
                if not blob or not 28 <= len(blob) <= MAX_BYTES + 28:
                    raise ExportUnavailable()
                payload = AESGCM(self.settings.key).decrypt(
                    blob[:12], blob[12:], _aad(job)
                )
            except (InvalidTag, ValueError):
                raise ExportUnavailable() from None
            _audit(
                session, business_id, actor, "export.downloaded", job.id, correlation
            )
            return payload

    def run_once(self):
        self.require_enabled()
        with self.sessions.begin() as session:
            session.execute(text("SET LOCAL statement_timeout = '12s'"))
            now = self.clock()
            job = session.scalar(
                select(ReportExport)
                .where(
                    ReportExport.state == "pending",
                    ReportExport.expires_at > now,
                )
                .order_by(ReportExport.created_at, ReportExport.id)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if job is None:
                return "idle"
            try:
                business, generation, notice = self._scope(
                    session, job.requester_id, job.business_id
                )
                if generation != job.membership_generation or notice != job.notice_id:
                    raise NotFound()
            except (Forbidden, NotFound, ConsentRequired):
                job.state, job.failure_code = "failed", "scope_changed"
                _audit(
                    session,
                    job.business_id,
                    job.requester_id,
                    "export.rejected",
                    job.id,
                    uuid4(),
                )
                return "scope_changed"
            low, high = period_bounds(job.start, job.end, business.timezone)
            view = _effective_view(job.business_id)
            rows = session.execute(
                select(view)
                .where(
                    view.c.occurred_at >= low,
                    view.c.occurred_at < high,
                    view.c.currency == business.base_currency,
                )
                .order_by(view.c.occurred_at, view.c.id)
                .limit(MAX_ROWS + 1)
            ).all()
            try:
                generated_at = self.clock()
                payload = render_csv(
                    rows, job.start, job.end, business.timezone, generated_at
                )
            except ExportTooLarge:
                job.state, job.failure_code = "failed", "too_large"
                _audit(
                    session,
                    job.business_id,
                    job.requester_id,
                    "export.rejected",
                    job.id,
                    uuid4(),
                )
                return "too_large"
            if job.expires_at <= self.clock():
                job.state = "expired"
                return "expired"
            nonce = os.urandom(12)
            job.payload = nonce + AESGCM(self.settings.key).encrypt(
                nonce, payload, _aad(job)
            )
            job.generated_at, job.state = generated_at, "ready"
            _audit(
                session,
                job.business_id,
                job.requester_id,
                "export.generated",
                job.id,
                uuid4(),
            )
            return "ready"

    def purge(self, *, limit=500):
        """Bounded maintenance, needs neither an encryption key nor an enabled worker."""
        if not 1 <= limit <= 1000:
            raise ValueError("Invalid purge limit.")
        with self.sessions.begin() as session:
            now = self.clock()
            rows = session.scalars(
                select(ReportExport)
                .where(
                    ReportExport.expires_at <= now,
                    ReportExport.state.in_(("pending", "ready")),
                )
                .order_by(ReportExport.expires_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
            ).all()
            for job in rows:
                job.payload = None
                job.state = "expired"
            stale = session.scalars(
                select(ReportExport.id)
                .where(
                    ReportExport.created_at <= now - METADATA_TTL,
                    ReportExport.state.in_(("expired", "failed", "cancelled")),
                )
                .order_by(ReportExport.created_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
            ).all()
            if stale:
                session.execute(delete(ReportExport).where(ReportExport.id.in_(stale)))
            return {"expired": len(rows), "metadata_purged": len(stale)}
