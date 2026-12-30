"""Capture worker and authenticated review. All financial effects are atomic and explicit."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text

from amka.application.capture import (
    QUESTIONS,
    CaptureCommand,
    ExtractionUnavailable,
    LocalExtractor,
    ReviewFields,
    answer_field,
    control_command,
    external_allowed,
    grounded_fields,
    manual_fields,
)
from amka.application.identity import AI_PURPOSE
from amka.application.ports import Conflict, NotFound
from amka.application.reporting import report_command
from amka.domain.ledger import DomainError, money
from amka.infrastructure.database.ledger import (
    _audit,
    _authorize,
    _commit_proposal,
    _outbox,
)
from amka.infrastructure.database.models import (
    AIExtractionAttempt,
    CaptureDraft,
    CaptureOutcome,
    ConsentRecord,
    InboundMessage,
    InboundPayload,
    Proposal,
    User,
)

ZONE = ZoneInfo("Africa/Johannesburg")
DRAFT_TTL = timedelta(minutes=30)
AI_USER_HOURLY_LIMIT = 20
AI_GLOBAL_DAILY_LIMIT = 200


@dataclass(frozen=True)
class CaptureContext:
    locale: str
    reference_date: date
    ai_consent_id: object
    writable: bool


def _view(draft):
    field = draft.clarification_field
    details = dict(draft.fields)
    if details.get("amount"):
        details["currency"] = "ZAR"
    return {
        "id": draft.id,
        "business_id": draft.business_id,
        "state": draft.state,
        "review_ref": draft.review_ref,
        "fields": details,
        "clarification_field": field,
        "question": QUESTIONS.get(field),
        "expires_at": draft.expires_at,
        "transaction_id": draft.transaction_id,
        "confirm_command": f"CONFIRM {draft.review_ref}"
        if draft.state == "pending"
        else None,
        "reject_command": f"REJECT {draft.review_ref}"
        if draft.state in ("pending", "clarification")
        else None,
        "answer_command": f"ANSWER {draft.review_ref}" if field else None,
    }


class PostgresCapture:
    def __init__(self, sessions, messaging, *, clock=None):
        self.sessions = sessions
        self.messaging = messaging
        self.clock = clock or (lambda: datetime.now(UTC))

    def _today(self):
        return self.clock().astimezone(ZONE).date()

    def _ai_consent(self, session, user_id):
        if not self.messaging.policy.ai_opt_in_enabled:
            return None
        return session.scalar(
            select(ConsentRecord.id).where(
                ConsentRecord.user_id == user_id,
                ConsentRecord.purpose == AI_PURPOSE,
                ConsentRecord.notice_version == self.messaging.policy.version,
                ConsentRecord.withdrawn_at.is_(None),
            )
        )

    def _row(self, session, work):
        row = session.scalar(
            select(InboundPayload)
            .where(InboundPayload.message_id == work.message_id)
            .with_for_update()
        )
        now = self.clock()
        if (
            row is None
            or row.lease_id != work.lease_id
            or row.leased_until is None
            or now >= row.leased_until
            or row.user_id != work.user_id
            or row.business_id != work.business_id
        ):
            return None
        if now >= row.expires_at:
            self.messaging._discard(session, row, "expired")
            return None
        if not self.messaging._work_authorized(session, row, now):
            self.messaging._discard(session, row, "not_authorized")
            return None
        if self.clock() >= row.leased_until:
            return None
        return row

    def _writable(self, session, scope):
        member = self.messaging._membership(session, scope.user_id, scope.business_id)
        return member is not None and member.role in ("owner", "editor")

    def context(self, work):
        with self.sessions.begin() as session:
            row = self._row(session, work)
            if row is None:
                return None
            event = session.get(InboundMessage, row.message_id)
            user = session.get(User, row.user_id)
            return CaptureContext(
                user.preferred_locale,
                event.received_at.astimezone(ZONE).date(),
                self._ai_consent(session, row.user_id),
                self._writable(session, row),
            )

    def reserve_external(self, work, consent_id):
        # Recheck current permissions immediately before the external call. Persist a
        # reservation even if a worker dies/provider times out; all attempts count.
        with self.sessions.begin() as session:
            row = self._row(session, work)
            if (
                row is None
                or not self._writable(session, row)
                or row.attempts != work.attempt
            ):
                return False
            if self._ai_consent(session, row.user_id) != consent_id:
                return False
            session.execute(text("SELECT pg_advisory_xact_lock(571300400)"))
            now = self.clock()
            if now >= row.leased_until:
                return False
            if (
                session.get(AIExtractionAttempt, (row.message_id, work.attempt))
                is not None
            ):
                return False
            user_count = session.scalar(
                select(func.count())
                .select_from(AIExtractionAttempt)
                .where(
                    AIExtractionAttempt.user_id == row.user_id,
                    AIExtractionAttempt.created_at > now - timedelta(hours=1),
                )
            )
            global_count = session.scalar(
                select(func.count())
                .select_from(AIExtractionAttempt)
                .where(AIExtractionAttempt.created_at > now - timedelta(days=1))
            )
            if (
                user_count >= AI_USER_HOURLY_LIMIT
                or global_count >= AI_GLOBAL_DAILY_LIMIT
            ):
                return False
            session.add(
                AIExtractionAttempt(
                    message_id=row.message_id,
                    attempt=work.attempt,
                    user_id=row.user_id,
                    consent_id=consent_id,
                    created_at=now,
                )
            )
            return True

    @staticmethod
    def _same_scope(draft, scope):
        return all(
            getattr(draft, field) == getattr(scope, field)
            for field in (
                "user_id",
                "business_id",
                "identity_id",
                "generation",
                "notice_id",
                "consent_id",
            )
        )

    def _expire(self, draft):
        if (
            draft.state in ("pending", "clarification")
            and self.clock() >= draft.expires_at
        ):
            draft.state = "expired"
            draft.fields = {}
            draft.clarification_field = None

    def _replace_fields(self, draft, fields, clarification):
        draft.fields = fields
        draft.clarification_field = clarification
        draft.state = "clarification" if clarification else "pending"
        draft.review_ref = uuid4()  # every change invalidates the previous review
        draft.ai_consent_id = None

    def _apply(self, session, draft, command, correlation):
        self._expire(draft)
        if command.action == "confirm" and draft.state == "confirmed":
            return "confirmed"
        if command.action == "reject" and draft.state == "rejected":
            return "rejected"
        if draft.state not in ("pending", "clarification"):
            return "expired" if draft.state == "expired" else "stale_review"
        if command.action == "reject":
            draft.state = "rejected"
            draft.fields = {}
            draft.clarification_field = None
            _audit(
                session,
                draft.business_id,
                draft.user_id,
                "capture.rejected",
                draft.id,
                correlation,
            )
            return "rejected"
        if command.action == "answer":
            if draft.state != "clarification":
                return "stale_review"
            try:
                fields, missing = answer_field(
                    draft.fields,
                    draft.clarification_field,
                    command.answer or "",
                    self._today(),
                )
            except DomainError:
                return "invalid_answer"
            self._replace_fields(draft, fields, missing)
            _audit(
                session,
                draft.business_id,
                draft.user_id,
                "capture.revised",
                draft.id,
                correlation,
            )
            return "clarification_required" if missing else "review_required"
        if command.action != "confirm" or draft.state != "pending":
            return (
                "clarification_required"
                if draft.state == "clarification"
                else "invalid_command"
            )
        # No financial row exists until exact review reference is explicitly confirmed.
        fields = manual_fields(
            ReviewFields(
                direction=draft.fields["direction"],
                amount=draft.fields["amount"],
                currency="ZAR",
                occurred_on=draft.fields["date"],
                description=draft.fields["description"],
            ),
            self._today(),
        )
        now = self.clock()
        if now >= draft.expires_at:
            self._expire(draft)
            return "expired"
        proposal = Proposal(
            business_id=draft.business_id,
            actor_id=draft.user_id,
            client_request_id=draft.id,
            direction=fields["direction"],
            amount=money(fields["amount"]),
            currency="ZAR",
            occurred_at=datetime.combine(
                date.fromisoformat(fields["date"]), time.min, ZONE
            ).astimezone(UTC),
            time_precision="date",
            description=fields["description"],
            source="whatsapp",
            expires_at=draft.expires_at,
        )
        session.add(proposal)
        session.flush()
        _audit(
            session,
            draft.business_id,
            draft.user_id,
            "proposal.created",
            proposal.id,
            correlation,
        )
        transaction = _commit_proposal(
            session, proposal, draft.user_id, correlation, now
        )
        draft.transaction_id = transaction.id
        draft.state = "confirmed"
        draft.fields = {}
        draft.clarification_field = None
        _audit(
            session,
            draft.business_id,
            draft.user_id,
            "capture.confirmed",
            draft.id,
            correlation,
        )
        return "confirmed"

    def _record_outcome(self, session, row, outcome, draft=None, *, period=None):
        session.add(
            CaptureOutcome(
                message_id=row.message_id,
                draft_id=draft.id if draft else None,
                review_ref=draft.review_ref if draft else None,
                user_id=row.user_id,
                business_id=row.business_id,
                identity_id=row.identity_id,
                generation=row.generation,
                notice_id=row.notice_id,
                consent_id=row.consent_id,
                outcome=outcome,
                report_start=period[0] if period else None,
                report_end=period[1] if period else None,
            )
        )
        # The eventual dispatcher must revalidate recipient scope and review reference.
        # This event has no text, address or financial details.
        _outbox(session, row.business_id, "capture.reply_requested", row.message_id)
        self.messaging._discard(session, row, "capture_" + outcome)
        return outcome

    def complete(self, work, candidate=None, *, ai_consent_id=None):
        """Apply a candidate or deterministic control command and finish the inbox atomically."""
        with self.sessions.begin() as session:
            session.execute(text("SET LOCAL lock_timeout = '3s'"))
            row = self._row(session, work)
            if row is None:
                return "stale_lease"
            event = session.get(InboundMessage, row.message_id)
            reference = event.received_at.astimezone(ZONE).date()
            period = report_command(work.body, reference)
            if period:
                return self._record_outcome(
                    session, row, "summary_requested", period=period
                )
            if not self._writable(session, row):
                return self._record_outcome(session, row, "read_only")
            command = control_command(work.body)
            if command:
                if command.review_ref is None:
                    return self._record_outcome(session, row, "invalid_command")
                draft = session.scalar(
                    select(CaptureDraft)
                    .where(
                        CaptureDraft.review_ref == command.review_ref,
                        CaptureDraft.user_id == row.user_id,
                        CaptureDraft.business_id == row.business_id,
                    )
                    .with_for_update()
                )
                if draft is None or not self._same_scope(draft, row):
                    return self._record_outcome(session, row, "stale_review")
                outcome = self._apply(session, draft, command, event.correlation_id)
                return self._record_outcome(session, row, outcome, draft)
            reservation = (
                session.get(AIExtractionAttempt, (row.message_id, work.attempt))
                if ai_consent_id is not None
                else None
            )
            if candidate is None or (
                ai_consent_id is not None
                and (
                    self._ai_consent(session, row.user_id) != ai_consent_id
                    or reservation is None
                    or reservation.consent_id != ai_consent_id
                )
            ):
                # If AI opt-in was withdrawn during the provider request, discard its result.
                candidate = LocalExtractor().interpret(
                    work.body,
                    session.get(User, row.user_id).preferred_locale,
                    reference,
                )
                ai_consent_id = None
            if candidate.intent != "record_transaction":
                return self._record_outcome(
                    session,
                    row,
                    "summary_help" if candidate.intent == "summary" else "unsupported",
                )
            fields, missing = grounded_fields(candidate, work.body, reference)
            if fields is None:
                return self._record_outcome(session, row, "unsupported")
            draft = CaptureDraft(
                origin_message_id=row.message_id,
                user_id=row.user_id,
                business_id=row.business_id,
                identity_id=row.identity_id,
                generation=row.generation,
                notice_id=row.notice_id,
                consent_id=row.consent_id,
                ai_consent_id=ai_consent_id,
                state="clarification" if missing else "pending",
                fields=fields,
                clarification_field=missing,
                created_at=self.clock(),
                expires_at=self.clock() + DRAFT_TTL,
            )
            session.add(draft)
            session.flush()
            _audit(
                session,
                row.business_id,
                row.user_id,
                "capture.draft_created",
                draft.id,
                event.correlation_id,
            )
            return self._record_outcome(
                session,
                row,
                "clarification_required" if missing else "review_required",
                draft,
            )

    def _web_scope(self, session, actor, business_id):
        _authorize(session, actor.user_id, business_id, write=True)
        if not self.messaging._session_valid(
            session, actor.user_id, actor.session_id, self.clock()
        ):
            raise NotFound()

    def _web_draft(self, session, actor, business_id, draft_id):
        self._web_scope(session, actor, business_id)
        draft = session.scalar(
            select(CaptureDraft)
            .where(
                CaptureDraft.id == draft_id,
                CaptureDraft.user_id == actor.user_id,
                CaptureDraft.business_id == business_id,
            )
            .with_for_update()
        )
        if draft is None or not self.messaging._work_authorized(
            session, draft, self.clock()
        ):
            raise NotFound()
        self._expire(draft)
        return draft

    def list(self, actor, business_id):
        with self.sessions.begin() as session:
            self._web_scope(session, actor, business_id)
            rows = session.scalars(
                select(CaptureDraft)
                .where(
                    CaptureDraft.user_id == actor.user_id,
                    CaptureDraft.business_id == business_id,
                )
                .order_by(CaptureDraft.created_at.desc(), CaptureDraft.id)
                .limit(50)
                .with_for_update()
            ).all()
            result = []
            for row in rows:
                if self.messaging._work_authorized(session, row, self.clock()):
                    self._expire(row)
                    result.append(_view(row))
            return result

    def get(self, actor, business_id, draft_id):
        with self.sessions.begin() as session:
            return _view(self._web_draft(session, actor, business_id, draft_id))

    def edit(self, actor, business_id, draft_id, command, correlation):
        with self.sessions.begin() as session:
            draft = self._web_draft(session, actor, business_id, draft_id)
            if draft.review_ref != command.review_ref or draft.state not in (
                "pending",
                "clarification",
            ):
                raise Conflict("The review changed or expired. Open the current draft.")
            fields = manual_fields(command.fields, self._today())
            self._replace_fields(draft, fields, None)
            _audit(
                session,
                business_id,
                actor.user_id,
                "capture.revised",
                draft.id,
                correlation,
            )
            return _view(draft)

    def action(self, actor, business_id, draft_id, command, correlation, action):
        with self.sessions.begin() as session:
            draft = self._web_draft(session, actor, business_id, draft_id)
            if draft.review_ref != command.review_ref:
                raise Conflict("The review changed or expired. Open the current draft.")
            outcome = self._apply(
                session,
                draft,
                CaptureCommand(
                    action, command.review_ref, getattr(command, "answer", None)
                ),
                correlation,
            )
            if outcome == "invalid_answer":
                raise DomainError("Answer the current clarification question.")
            if (
                outcome in ("expired", "stale_review", "clarification_required")
                and action == "confirm"
            ):
                raise Conflict(
                    "The draft is expired, changed, or still needs clarification."
                )
            if outcome in ("expired", "stale_review"):
                raise Conflict("The draft is no longer active.")
            return _view(draft)

    def purge_expired(self, limit=1000):
        if not 1 <= limit <= 1000:
            raise ValueError("Cleanup batch must be 1-1000.")
        with self.sessions.begin() as session:
            rows = session.scalars(
                select(CaptureDraft)
                .where(
                    CaptureDraft.state.in_(("pending", "clarification")),
                    CaptureDraft.expires_at <= self.clock(),
                )
                .order_by(CaptureDraft.expires_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
            ).all()
            for draft in rows:
                self._expire(draft)
            return len(rows)


class CaptureProcessor:
    """Separate inference from DB locks; results are untrusted until reviewed."""

    def __init__(self, messaging, capture, external=None):
        self.messaging = messaging
        self.capture = capture
        self.external = external
        self.local = LocalExtractor()

    def run_once(self):
        work = self.messaging.claim()
        if work is None:
            return "idle"
        context = self.capture.context(work)
        if context is None:
            return "stale_lease"
        if (
            control_command(work.body)
            or report_command(work.body, context.reference_date)
            or not context.writable
        ):
            return self.capture.complete(work)
        candidate = self.local.interpret(
            work.body, context.locale, context.reference_date
        )
        ai_id = None
        if (
            self.external is not None
            and context.ai_consent_id is not None
            and external_allowed(work.body)
            and not candidate.ready_for_proposal(min_confidence=0.9)
            and candidate.intent != "summary"
            and self.capture.reserve_external(work, context.ai_consent_id)
        ):
            try:
                candidate = self.external.interpret(
                    work.body, context.locale, context.reference_date
                )
                ai_id = context.ai_consent_id
            except ExtractionUnavailable:
                if work.attempt < 3:
                    if self.messaging.finish(
                        work.message_id, work.lease_id, retry=True
                    ):
                        return "retry_wait"
                    return "stale_lease"
                # After bounded retries, safe local clarification/unsupported outcome.
        return self.capture.complete(work, candidate, ai_consent_id=ai_id)
