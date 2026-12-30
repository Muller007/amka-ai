"""Bounded reply dispatch from durable outbox; no delivery attempt changes the ledger."""

import hmac
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, text

from amka.application.capture import QUESTIONS
from amka.application.messaging import WebhookMalformed
from amka.application.outbound import (
    ProviderRateLimited,
    ProviderRejected,
    ProviderUnavailable,
    ProviderUncertain,
    Reply,
)
from amka.infrastructure.database.capture import PostgresCapture
from amka.infrastructure.database.ledger import _summary
from amka.infrastructure.database.models import (
    Business,
    CaptureDraft,
    CaptureOutcome,
    InboundMessage,
    MessagingIdentity,
    OutboundReply,
    OutboxEvent,
)
from amka.infrastructure.messaging.twilio import MESSAGE, PHONE

REPLY_EVENT = "capture.reply_requested"
REPLY_TTL = timedelta(minutes=30)
CLAIM_TTL = timedelta(minutes=2)
MAX_ATTEMPTS = 3
STATUS_INTERVAL = timedelta(minutes=1)
STATUS_TTL = timedelta(days=1)
USER_HOURLY_ATTEMPTS = 30
GLOBAL_DAILY_ATTEMPTS = 300


@dataclass(frozen=True)
class ReplyClaim:
    id: UUID
    attempt: int
    inbound_sid: str = field(repr=False)


def _clean(value):
    # Prevent multiline or control/format characters in user-authored labels.
    return " ".join("".join(c if c.isprintable() else " " for c in value).split())


def _render(outcome, draft, business, session):
    name = _clean(business.display_name)
    prefix = f"AMKA | {name}\n"
    if outcome.outcome in (
        "review_required",
        "clarification_required",
        "invalid_answer",
    ):
        fields = draft.fields
        lines = [
            f"Type: {fields['direction']}" if fields.get("direction") else None,
            f"Amount: R{fields['amount']}" if fields.get("amount") else None,
            f"Date: {fields['date']}" if fields.get("date") else None,
            f"Description: {fields['description']}"
            if fields.get("description")
            else None,
        ]
        details = "\n".join(line for line in lines if line)
        if draft.state == "clarification":
            return (
                prefix
                + "Draft — not recorded.\n"
                + details
                + "\n"
                + QUESTIONS[draft.clarification_field]
                + f"\nReply: ANSWER {draft.review_ref} <your answer>"
                + f"\nCancel: REJECT {draft.review_ref}"
            )
        return (
            prefix
            + "Review this draft — not recorded.\n"
            + details
            + f"\nConfirm: CONFIRM {draft.review_ref}"
            + f"\nCancel: REJECT {draft.review_ref}"
            + "\nFor corrections, reject and enter the correct details or edit the draft in the authenticated web app."
        )
    if outcome.outcome == "summary_requested":
        report = _summary(session, business, outcome.report_start, outcome.report_end)
        last = outcome.report_end - timedelta(days=1)
        heading = prefix + f"Recorded activity | {outcome.report_start} to {last}\n"
        if not report["has_records"]:
            return (
                heading + "No confirmed records for this period. Activity is unknown."
            )
        return (
            heading
            + f"Income: R{report['recorded_income']}\n"
            + f"Expenses: R{report['recorded_expenses']}\n"
            + f"Net recorded movement: R{report['net_recorded_movement']}\n"
            + f"Confirmed records: {report['confirmed_count']}\n"
            + "Recorded activity only. Missing entries mean unknown activity. This is not a bank balance or profit."
        )
    replies = {
        "confirmed": "Your transaction confirmation was recorded. Check the ledger for the current record.",
        "rejected": "Draft rejected. No transaction was posted from this draft.",
        "expired": "This draft expired. Enter the transaction again to review it.",
        "stale_review": "That review is no longer current. Open your latest draft or enter the transaction again.",
        "invalid_command": "Use the complete confirmation or rejection command from the current review. A bare yes does not post a transaction.",
        "unsupported": "I could not safely identify one transaction. Try: I sold bread for R250 today. For reports, reply SUMMARY TODAY.",
        "read_only": "Your current business access is read-only. You can request reports using SUMMARY TODAY, SUMMARY WEEK or SUMMARY MONTH.",
        "summary_help": "Choose a report: SUMMARY TODAY, SUMMARY YESTERDAY, SUMMARY WEEK (Monday to today), or SUMMARY MONTH (month to date).",
        # Old records predate report support: only safe help, never infer a financial period.
        "summary_pending": "Send SUMMARY TODAY, SUMMARY YESTERDAY, SUMMARY WEEK or SUMMARY MONTH for a new report.",
    }
    message = replies.get(outcome.outcome)
    return prefix + message if message else None


class PostgresOutbound:
    def __init__(self, sessions, messaging, *, clock=None):
        self.sessions = sessions
        self.messaging = messaging
        self.clock = clock or (lambda: datetime.now(UTC))

    def _stop(self, event, delivery, state, reason):
        delivery.state = state
        delivery.reason = reason
        delivery.checked_at = self.clock()
        event.state = "sent" if state in ("accepted", "delivered", "read") else "failed"

    def _scope(self, session, event):
        outcome = session.get(CaptureOutcome, event.resource_id)
        inbound = session.get(InboundMessage, event.resource_id)
        now = self.clock()
        if (
            outcome is None
            or inbound is None
            or outcome.business_id != event.business_id
            or inbound.identity_id != outcome.identity_id
            or inbound.provider != self.messaging.gateway.provider
            or inbound.state != "processed"
            or inbound.disposition != "capture_" + outcome.outcome
            or not MESSAGE.fullmatch(inbound.provider_event_id)
            or not (inbound.received_at <= now < inbound.received_at + REPLY_TTL)
            or not self.messaging._work_authorized(session, outcome, now)
        ):
            return None
        link = session.get(MessagingIdentity, outcome.identity_id)
        business = session.get(Business, outcome.business_id)
        member = self.messaging._membership(
            session, outcome.user_id, outcome.business_id
        )
        if not member or not business:
            return None
        # Reports require read access; draft data and confirmations require write access.
        if outcome.outcome not in (
            "summary_requested",
            "summary_help",
            "summary_pending",
            "read_only",
        ) and member.role not in ("owner", "editor"):
            return None
        draft = None
        if outcome.draft_id is not None:
            draft = session.scalar(
                select(CaptureDraft)
                .where(CaptureDraft.id == outcome.draft_id)
                .with_for_update()
            )
            if (
                draft is None
                or not PostgresCapture._same_scope(draft, outcome)
                or draft.review_ref != outcome.review_ref
            ):
                return None
            if outcome.outcome in (
                "review_required",
                "clarification_required",
                "invalid_answer",
            ):
                expected = (
                    "pending"
                    if outcome.outcome == "review_required"
                    else "clarification"
                )
                if draft.state != expected or now >= draft.expires_at:
                    return None
            if outcome.outcome == "confirmed" and draft.state != "confirmed":
                return None
            if outcome.outcome == "rejected" and draft.state != "rejected":
                return None
        elif outcome.outcome in (
            "review_required",
            "clarification_required",
            "invalid_answer",
            "confirmed",
            "rejected",
        ):
            return None
        return outcome, inbound, link, business, draft

    def claim(self):
        self.messaging.require_enabled()
        with self.sessions.begin() as session:
            session.execute(text("SET LOCAL lock_timeout = '3s'"))
            now = self.clock()
            event = session.scalar(
                select(OutboxEvent)
                .where(
                    OutboxEvent.event_type == REPLY_EVENT,
                    OutboxEvent.state == "pending",
                    OutboxEvent.available_at <= now,
                )
                .order_by(OutboxEvent.available_at, OutboxEvent.id)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if event is None:
                return None
            delivery = session.get(OutboundReply, event.id)
            if delivery is None:
                delivery = OutboundReply(
                    outbox_id=event.id, state="working", claimed_at=now, checked_at=now
                )
                session.add(delivery)
            elif delivery.state != "retry_wait":
                self._stop(event, delivery, "uncertain", "inconsistent_state")
                return "uncertain"
            scope = self._scope(session, event)
            if scope is None:
                self._stop(event, delivery, "suppressed", "expired_or_not_authorized")
                return "suppressed"
            if event.attempts >= MAX_ATTEMPTS:
                self._stop(event, delivery, "failed", "retry_exhausted")
                return "failed"
            # Serialize reservation across workers before external calls. Counts include
            # previous attempts for a recently claimed reply (conservative over-count).
            session.execute(text("SELECT pg_advisory_xact_lock(571300500)"))
            recent = (
                select(func.coalesce(func.sum(OutboxEvent.attempts), 0))
                .join(OutboundReply, OutboundReply.outbox_id == OutboxEvent.id)
                .join(
                    CaptureOutcome, CaptureOutcome.message_id == OutboxEvent.resource_id
                )
                .where(OutboxEvent.event_type == REPLY_EVENT)
            )
            user_count = session.scalar(
                recent.where(
                    CaptureOutcome.user_id == scope[0].user_id,
                    OutboundReply.claimed_at > now - timedelta(hours=1),
                )
            )
            global_count = session.scalar(
                recent.where(
                    OutboundReply.claimed_at > now - timedelta(days=1),
                )
            )
            if (
                user_count >= USER_HOURLY_ATTEMPTS
                or global_count >= GLOBAL_DAILY_ATTEMPTS
            ):
                self._stop(event, delivery, "suppressed", "reply_quota")
                return "suppressed"
            delivery.state = "working"
            delivery.reason = None
            delivery.claimed_at = now
            delivery.checked_at = now
            event.state = "processing"
            event.attempts += 1
            return ReplyClaim(event.id, event.attempts, scope[1].provider_event_id)

    def _lock_claim(self, session, claim):
        event = session.scalar(
            select(OutboxEvent)
            .where(OutboxEvent.id == claim.id, OutboxEvent.event_type == REPLY_EVENT)
            .with_for_update()
        )
        delivery = session.get(OutboundReply, claim.id)
        if (
            event is None
            or delivery is None
            or event.state != "processing"
            or event.attempts != claim.attempt
            or delivery.state != "working"
        ):
            return None, None
        return event, delivery

    def prepare(self, claim, origin):
        """Resolve destination from provider metadata, then recheck scope and render."""
        with self.sessions.begin() as session:
            session.execute(text("SET LOCAL lock_timeout = '3s'"))
            event, delivery = self._lock_claim(session, claim)
            if event is None:
                return None
            now = self.clock()
            scope = self._scope(session, event)
            if scope is None:
                self._stop(event, delivery, "suppressed", "expired_or_not_authorized")
                return None
            outcome, inbound, link, business, draft = scope
            gateway = self.messaging.gateway
            if (
                origin.sid != inbound.provider_event_id
                or origin.account != gateway.settings.account_sid
                or origin.direction != "inbound"
                or origin.receiver != gateway.settings.receiver
                or not isinstance(origin.sender, str)
                or not origin.sender.startswith("whatsapp:")
                or not PHONE.fullmatch(origin.sender.removeprefix("whatsapp:"))
                or not isinstance(origin.created_at, datetime)
                or origin.created_at.tzinfo is None
                or origin.created_at.utcoffset() is None
                or origin.created_at > now + timedelta(seconds=60)
                or origin.created_at > inbound.received_at + timedelta(seconds=60)
                or now >= origin.created_at + REPLY_TTL
                or now >= delivery.claimed_at + CLAIM_TTL
            ):
                self._stop(event, delivery, "suppressed", "origin_not_verified")
                return None
            try:
                subject = gateway.subject_hash(origin.sender.removeprefix("whatsapp:"))
            except WebhookMalformed:
                self._stop(event, delivery, "suppressed", "origin_not_verified")
                return None
            if not hmac.compare_digest(subject, link.provider_subject_hash):
                self._stop(event, delivery, "suppressed", "origin_not_verified")
                return None
            body = _render(outcome, draft, business, session)
            deadline = min(
                inbound.received_at + REPLY_TTL, origin.created_at + REPLY_TTL
            )
            if draft is not None and draft.state in ("pending", "clarification"):
                deadline = min(deadline, draft.expires_at)
            seconds = min(300, int((deadline - self.clock()).total_seconds()))
            if not body or len(body) > 1500 or seconds < 1:
                self._stop(event, delivery, "suppressed", "reply_unavailable")
                return None
            # Claim already durable; request starts immediately after this final check.
            return Reply(origin.sender, body, seconds)

    def finish(self, claim, state, *, reason=None, receipt=None):
        with self.sessions.begin() as session:
            event, delivery = self._lock_claim(session, claim)
            if event is None:
                return "stale_claim"
            if state == "retry_wait":
                if event.attempts < MAX_ATTEMPTS:
                    event.state = "pending"
                    event.available_at = self.clock() + timedelta(
                        seconds=30 * 2 ** (event.attempts - 1)
                    )
                    delivery.state = "retry_wait"
                    delivery.reason = reason
                    delivery.checked_at = self.clock()
                    return state
                state, reason = "failed", "retry_exhausted"
            if receipt is not None:
                # Receipt is the actual provider response, not a delivery guarantee.
                if not MESSAGE.fullmatch(receipt.sid) or receipt.state not in (
                    "accepted",
                    "delivered",
                    "read",
                    "failed",
                ):
                    state, reason = "uncertain", "invalid_receipt"
                else:
                    delivery.provider_sid = receipt.sid
                    state = receipt.state
            self._stop(event, delivery, state, reason)
            return state

    def expire_claims(self, limit=100):
        """A dead worker may have sent; never requeue an ambiguous claim."""
        if not 1 <= limit <= 1000:
            raise ValueError("Maintenance batch must be 1-1000.")
        with self.sessions.begin() as session:
            rows = session.execute(
                select(OutboxEvent, OutboundReply)
                .join(OutboundReply, OutboundReply.outbox_id == OutboxEvent.id)
                .where(
                    OutboxEvent.event_type == REPLY_EVENT,
                    OutboxEvent.state == "processing",
                    OutboundReply.state == "working",
                    OutboundReply.claimed_at <= self.clock() - CLAIM_TTL,
                )
                .order_by(OutboundReply.claimed_at)
                .limit(limit)
                .with_for_update(skip_locked=True, of=OutboxEvent)
            ).all()
            for event, delivery in rows:
                self._stop(event, delivery, "uncertain", "worker_interrupted")
            return len(rows)

    def expire_pending(self, limit=1000):
        """Suppress abandoned expired reply requests; no provider configuration needed."""
        if not 1 <= limit <= 1000:
            raise ValueError("Maintenance batch must be 1-1000.")
        with self.sessions.begin() as session:
            rows = session.scalars(
                select(OutboxEvent)
                .join(InboundMessage, InboundMessage.id == OutboxEvent.resource_id)
                .where(
                    OutboxEvent.event_type == REPLY_EVENT,
                    OutboxEvent.state == "pending",
                    InboundMessage.received_at <= self.clock() - REPLY_TTL,
                )
                .order_by(InboundMessage.received_at)
                .limit(limit)
                .with_for_update(skip_locked=True, of=OutboxEvent)
            ).all()
            for event in rows:
                now = self.clock()
                delivery = session.get(OutboundReply, event.id)
                if delivery is None:
                    delivery = OutboundReply(
                        outbox_id=event.id,
                        state="suppressed",
                        claimed_at=now,
                        checked_at=now,
                    )
                    session.add(delivery)
                self._stop(event, delivery, "suppressed", "expired")
            return len(rows)

    def expire_statuses(self, limit=1000):
        """A provider acceptance is not proof of delivery, including while worker is off."""
        if not 1 <= limit <= 1000:
            raise ValueError("Maintenance batch must be 1-1000.")
        with self.sessions.begin() as session:
            rows = session.execute(
                select(OutboxEvent, OutboundReply)
                .join(OutboundReply, OutboundReply.outbox_id == OutboxEvent.id)
                .where(
                    OutboxEvent.event_type == REPLY_EVENT,
                    OutboundReply.state == "accepted",
                    OutboundReply.claimed_at <= self.clock() - STATUS_TTL,
                )
                .order_by(OutboundReply.claimed_at)
                .limit(limit)
                .with_for_update(skip_locked=True, of=OutboxEvent)
            ).all()
            for event, delivery in rows:
                self._stop(event, delivery, "uncertain", "delivery_unverified")
            return len(rows)

    def reconcile_once(self, provider):
        """Read known provider SID status only; never send or expose reply text."""
        self.messaging.require_enabled()
        with self.sessions.begin() as session:
            row = session.execute(
                select(OutboxEvent, OutboundReply)
                .join(OutboundReply, OutboundReply.outbox_id == OutboxEvent.id)
                .where(
                    OutboxEvent.event_type == REPLY_EVENT,
                    OutboundReply.state == "accepted",
                    OutboundReply.checked_at <= self.clock() - STATUS_INTERVAL,
                )
                .order_by(OutboundReply.checked_at)
                .limit(1)
                .with_for_update(skip_locked=True, of=OutboxEvent)
            ).one_or_none()
            if row is None:
                return "idle"
            event, delivery = row
            if self.clock() >= delivery.claimed_at + STATUS_TTL:
                self._stop(event, delivery, "uncertain", "delivery_unverified")
                return "uncertain"
            # Delivery polling reads provider metadata and may also retrieve provider-held
            # content. Stop even those lookups after link/context/consent revocation.
            outcome = session.get(CaptureOutcome, event.resource_id)
            inbound = session.get(InboundMessage, event.resource_id)
            if (
                outcome is None
                or inbound is None
                or outcome.business_id != event.business_id
                or inbound.identity_id != outcome.identity_id
                or inbound.provider != self.messaging.gateway.provider
                or not self.messaging._work_authorized(session, outcome, self.clock())
            ):
                self._stop(event, delivery, "uncertain", "status_not_authorized")
                return "uncertain"
            # Reserve poll time before provider read; concurrent callers can't duplicate this poll.
            delivery.checked_at = self.clock()
            event_id, sid = event.id, delivery.provider_sid
        try:
            receipt = provider.status(sid)
        except (ProviderUnavailable, ProviderRejected, ProviderUncertain):
            return "status_unavailable"
        if receipt.sid != sid or receipt.state not in (
            "accepted",
            "delivered",
            "read",
            "failed",
        ):
            return "status_unavailable"
        with self.sessions.begin() as session:
            event = session.scalar(
                select(OutboxEvent).where(OutboxEvent.id == event_id).with_for_update()
            )
            delivery = session.get(OutboundReply, event_id)
            if (
                event is None
                or delivery is None
                or delivery.state != "accepted"
                or delivery.provider_sid != sid
            ):
                return "stale_status"
            self._stop(event, delivery, receipt.state, "provider_status")
            return receipt.state


class ReplyDispatcher:
    def __init__(self, store, provider):
        self.store = store
        self.provider = provider

    def run_once(self):
        claim = self.store.claim()
        if claim is None:
            return "idle"
        if isinstance(claim, str):
            return claim
        try:
            origin = self.provider.origin(claim.inbound_sid)
        except ProviderRejected:
            return self.store.finish(claim, "suppressed", reason="origin_not_verified")
        except ProviderUnavailable:
            return self.store.finish(claim, "retry_wait", reason="lookup_unavailable")
        reply = self.store.prepare(claim, origin)
        if reply is None:
            return "suppressed"
        try:
            receipt = self.provider.send(reply)
        except ProviderRateLimited:
            return self.store.finish(claim, "retry_wait", reason="rate_limited")
        except ProviderRejected:
            return self.store.finish(claim, "failed", reason="provider_rejected")
        except Exception:  # noqa: BLE001 - provider boundary; ambiguity must not trigger a resend.
            return self.store.finish(claim, "uncertain", reason="ambiguous_send")
        return self.store.finish(claim, "accepted", receipt=receipt)
