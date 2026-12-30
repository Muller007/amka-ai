"""Transactional application adapter. All resource access is tenant-scoped."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, localcontext
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import Date, and_, case, cast, func, literal, select

from amka.application.contracts import ProposalInput
from amka.application.ports import Conflict, Forbidden, NotFound
from amka.application.reporting import calendar_period
from amka.domain.ledger import DomainError, money, period_bounds, utc_time
from amka.infrastructure.database.models import (
    Adjustment,
    AuditEvent,
    Business,
    FinancialTransaction,
    Membership,
    OutboxEvent,
    Proposal,
    User,
)

DISCLAIMER = "Based only on confirmed recorded entries; missing records mean unknown activity. Net recorded movement is not a balance, accounting profit or taxable profit."


def _amount(value: Decimal) -> str:
    return format(value, ".4f")


def _proposal(p: Proposal) -> dict:
    return {
        "id": p.id,
        "business_id": p.business_id,
        "state": p.state,
        "direction": p.direction,
        "amount": _amount(p.amount),
        "currency": p.currency,
        "occurred_at": p.occurred_at,
        "time_precision": p.time_precision,
        "description": p.description,
        "expires_at": p.expires_at,
    }


def _transaction(t: FinancialTransaction) -> dict:
    return {
        "id": t.id,
        "business_id": t.business_id,
        "proposal_id": t.proposal_id,
        "direction": t.direction,
        "amount": _amount(t.amount),
        "currency": t.currency,
        "occurred_at": t.occurred_at,
        "time_precision": t.time_precision,
        "recorded_at": t.recorded_at,
        "source": t.source,
        "description": t.description,
    }


def _adjustment(a: Adjustment) -> dict:
    return {
        "id": a.id,
        "transaction_id": a.transaction_id,
        "sequence": a.sequence,
        "kind": a.kind,
        "reason": a.reason,
        "direction": a.direction,
        "amount": _amount(a.amount) if a.amount is not None else None,
        "currency": a.currency,
        "occurred_at": a.occurred_at,
        "description": a.description,
        "actor_id": a.actor_id,
        "recorded_at": a.recorded_at,
    }


def _matches(record, command):
    return (
        record.direction == command.direction
        and record.amount == money(command.amount)
        and record.currency == command.currency
        and record.occurred_at == command.occurred_at
        and record.description == command.description
    )


def _membership_query(actor: UUID):
    return (
        select(Business, Membership.role)
        .join(Membership, Membership.business_id == Business.id)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.user_id == actor,
            Membership.status == "active",
            Business.status == "active",
            User.status == "active",
        )
    )


def _authorize(session, actor, business_id, write=False):
    query = _membership_query(actor).where(Business.id == business_id)
    if write:
        # Serializes command retries and membership changes at the business boundary.
        query = query.with_for_update(of=(Business, Membership, User))
    else:
        query = query.with_for_update(read=True, of=(Business, Membership, User))
    row = session.execute(query).one_or_none()
    if row is None:
        raise NotFound()
    if write and row.role not in ("owner", "editor"):
        raise Forbidden("Write access requires an active owner or editor.")
    return row[0]


def _scoped_business_id(session, actor, model, resource_id):
    query = (
        _membership_query(actor)
        .join(model, model.business_id == Business.id)
        .where(model.id == resource_id)
    )
    row = session.execute(query).one_or_none()
    if row is None:
        raise NotFound()
    return row[0].id


def _audit(session, business, actor, action, resource, correlation):
    session.add(
        AuditEvent(
            business_id=business,
            actor_id=actor,
            action=action,
            resource_id=resource,
            correlation_id=correlation,
        )
    )


def _outbox(session, business, event, resource):
    # No raw message, phone number, amount, or financial description in payload.
    session.add(
        OutboxEvent(
            business_id=business,
            event_type=event,
            resource_id=resource,
            payload={"resource_id": str(resource)},
        )
    )


def _commit_proposal(session, proposal, actor, correlation, now):
    """Called only after scoped explicit confirmation under a transaction/row lock."""
    if proposal.state != "pending" or proposal.expires_at <= now:
        raise Conflict("Proposal is not pending or has expired.")
    tx = FinancialTransaction(
        business_id=proposal.business_id,
        proposal_id=proposal.id,
        actor_id=actor,
        direction=proposal.direction,
        amount=money(proposal.amount),
        currency=proposal.currency,
        occurred_at=proposal.occurred_at,
        description=proposal.description,
        time_precision=proposal.time_precision,
        source=proposal.source,
    )
    session.add(tx)
    session.flush()
    proposal.state = "confirmed"
    _audit(
        session,
        proposal.business_id,
        actor,
        "transaction.confirmed",
        tx.id,
        correlation,
    )
    _outbox(session, proposal.business_id, "transaction.confirmed", tx.id)
    return tx


def _effective_view(business_id):
    """Preserve original rows; compute effective values from latest scoped adjustment."""
    latest = (
        select(
            Adjustment.transaction_id,
            Adjustment.kind,
            Adjustment.amount,
            Adjustment.direction,
            Adjustment.currency,
            Adjustment.occurred_at,
            Adjustment.description,
            func.row_number()
            .over(
                partition_by=Adjustment.transaction_id,
                order_by=Adjustment.sequence.desc(),
            )
            .label("rank"),
        )
        .where(Adjustment.business_id == business_id)
        .subquery()
    )
    t = FinancialTransaction
    return (
        select(
            t.id,
            t.recorded_at,
            t.source,
            case(
                (latest.c.kind == "correct", literal("timestamp")),
                else_=t.time_precision,
            ).label("time_precision"),
            func.coalesce(latest.c.direction, t.direction).label("direction"),
            func.coalesce(latest.c.amount, t.amount).label("amount"),
            func.coalesce(latest.c.currency, t.currency).label("currency"),
            func.coalesce(latest.c.occurred_at, t.occurred_at).label("occurred_at"),
            func.coalesce(latest.c.description, t.description).label("description"),
        )
        .outerjoin(latest, and_(latest.c.transaction_id == t.id, latest.c.rank == 1))
        .where(
            t.business_id == business_id,
            func.coalesce(latest.c.kind, literal("original")) != "void",
        )
        .subquery()
    )


def _report_rows(session, business, start, end):
    """One snapshot query over the effective ledger, grouped by local calendar day."""
    low, high = period_bounds(start, end, business.timezone)
    view = _effective_view(business.id)
    day = cast(func.timezone(business.timezone, view.c.occurred_at), Date).label("day")
    return session.execute(
        select(
            day,
            func.coalesce(
                func.sum(case((view.c.direction == "income", view.c.amount), else_=0)),
                0,
            ).label("income"),
            func.coalesce(
                func.sum(case((view.c.direction == "expense", view.c.amount), else_=0)),
                0,
            ).label("expenses"),
            func.count().label("count"),
        )
        .where(
            view.c.occurred_at >= low,
            view.c.occurred_at < high,
            view.c.currency == business.base_currency,
        )
        .group_by(day)
        .order_by(day)
    ).all()


def _figures(income, expenses, count):
    with localcontext() as context:
        context.prec = 60
        return {
            "confirmed_count": count,
            "has_records": count > 0,
            "recorded_income": _amount(income) if count else None,
            "recorded_expenses": _amount(expenses) if count else None,
            "net_recorded_movement": _amount(income - expenses) if count else None,
        }


def _report_summary(business, start, end, rows):
    # Numeric sums are exact; use a sufficiently wide context for bounded PostgreSQL totals.
    with localcontext() as context:
        context.prec = 60
        income = sum((row.income for row in rows), Decimal(0))
        expenses = sum((row.expenses for row in rows), Decimal(0))
        count = sum(row.count for row in rows)
        return {
            "period_start": start,
            "period_end_exclusive": end,
            "timezone": business.timezone,
            "currency": business.base_currency,
            **_figures(income, expenses, count),
            "caveat": DISCLAIMER,
        }


def _summary(session, business, start, end):
    return _report_summary(
        business, start, end, _report_rows(session, business, start, end)
    )


class PostgresLedger:
    def __init__(self, sessions, clock=lambda: datetime.now(UTC)):
        self.sessions = sessions
        self.clock = clock

    def _ensure_current(self, command: ProposalInput):
        if utc_time(command.occurred_at) > self.clock():
            raise DomainError("Transaction date cannot be in the future.")

    def me(self, actor: UUID):
        with self.sessions.begin() as session:
            user = session.scalar(
                select(User).where(User.id == actor, User.status == "active")
            )
            if user is None:
                raise NotFound()
            return {
                "id": user.id,
                "preferred_locale": user.preferred_locale,
                "status": user.status,
            }

    def businesses(self, actor):
        with self.sessions.begin() as session:
            return [
                {
                    "id": b.id,
                    "display_name": b.display_name,
                    "business_type": b.business_type,
                    "currency": b.base_currency,
                    "timezone": b.timezone,
                    "role": role,
                }
                for b, role in session.execute(
                    _membership_query(actor).order_by(Business.id)
                )
            ]

    def propose(self, actor, business, request_id, command, correlation):
        with self.sessions.begin() as session:
            _authorize(session, actor, business, write=True)
            existing = session.scalar(
                select(Proposal).where(
                    Proposal.business_id == business,
                    Proposal.actor_id == actor,
                    Proposal.client_request_id == request_id,
                )
            )
            if existing is not None:
                if not _matches(existing, command):
                    raise Conflict(
                        "Idempotency key was already used for another proposal."
                    )
                return _proposal(existing)
            self._ensure_current(command)
            proposal = Proposal(
                business_id=business,
                actor_id=actor,
                client_request_id=request_id,
                direction=command.direction,
                amount=money(command.amount),
                currency=command.currency,
                occurred_at=command.occurred_at,
                description=command.description,
                source="web",
                expires_at=self.clock() + timedelta(minutes=30),
            )
            session.add(proposal)
            session.flush()
            _audit(
                session, business, actor, "proposal.created", proposal.id, correlation
            )
            return _proposal(proposal)

    def confirm(self, actor, proposal_id, correlation):
        with self.sessions.begin() as session:
            business = _scoped_business_id(session, actor, Proposal, proposal_id)
            _authorize(session, actor, business, write=True)
            proposal = session.scalar(
                select(Proposal)
                .where(Proposal.id == proposal_id, Proposal.business_id == business)
                .with_for_update()
            )
            if proposal is None:
                raise NotFound()
            existing = session.scalar(
                select(FinancialTransaction).where(
                    FinancialTransaction.proposal_id == proposal_id,
                    FinancialTransaction.business_id == business,
                )
            )
            if existing is not None:
                return _transaction(existing)
            if proposal.source != "web":
                raise Conflict("Use the capture review workflow for this proposal.")
            tx = _commit_proposal(session, proposal, actor, correlation, self.clock())
            return _transaction(tx)

    def reject(self, actor, proposal_id, correlation):
        with self.sessions.begin() as session:
            business = _scoped_business_id(session, actor, Proposal, proposal_id)
            _authorize(session, actor, business, write=True)
            p = session.scalar(
                select(Proposal)
                .where(Proposal.id == proposal_id, Proposal.business_id == business)
                .with_for_update()
            )
            if p is None:
                raise NotFound()
            if p.state == "confirmed":
                raise Conflict("Use an adjustment to change a confirmed transaction.")
            if p.state != "rejected":
                p.state = "rejected"
                _audit(session, business, actor, "proposal.rejected", p.id, correlation)
            return _proposal(p)

    def adjust(self, actor, transaction_id, request_id, command, correlation):
        if (command.kind == "correct") != (command.replacement is not None):
            raise DomainError("A correction needs replacement fields; a void does not.")
        with self.sessions.begin() as session:
            business = _scoped_business_id(
                session, actor, FinancialTransaction, transaction_id
            )
            _authorize(session, actor, business, write=True)
            transaction = session.scalar(
                select(FinancialTransaction)
                .where(
                    FinancialTransaction.id == transaction_id,
                    FinancialTransaction.business_id == business,
                )
                .with_for_update()
            )
            if transaction is None:
                raise NotFound()
            existing = session.scalar(
                select(Adjustment).where(
                    Adjustment.transaction_id == transaction_id,
                    Adjustment.business_id == business,
                    Adjustment.actor_id == actor,
                    Adjustment.request_id == request_id,
                )
            )
            if existing is not None:
                if (
                    existing.kind != command.kind
                    or existing.reason != command.reason
                    or (
                        command.expected_revision is not None
                        and existing.sequence - 1 != command.expected_revision
                    )
                    or (
                        command.replacement is not None
                        and not _matches(existing, command.replacement)
                    )
                ):
                    raise Conflict(
                        "Idempotency key was already used for another adjustment."
                    )
                return _adjustment(existing)
            last = session.scalar(
                select(Adjustment)
                .where(
                    Adjustment.transaction_id == transaction_id,
                    Adjustment.business_id == business,
                )
                .order_by(Adjustment.sequence.desc())
                .limit(1)
            )
            if command.expected_revision is not None and command.expected_revision != (
                last.sequence if last else 0
            ):
                raise Conflict(
                    "The transaction changed. Review its latest revision before adjusting."
                )
            if last is not None and last.kind == "void":
                raise Conflict("A voided transaction cannot be changed.")
            replacement = command.replacement
            fields = {}
            if replacement is not None:
                self._ensure_current(replacement)
                fields = {
                    "direction": replacement.direction,
                    "amount": money(replacement.amount),
                    "currency": replacement.currency,
                    "occurred_at": replacement.occurred_at,
                    "description": replacement.description,
                }
            a = Adjustment(
                transaction_id=transaction_id,
                business_id=business,
                actor_id=actor,
                request_id=request_id,
                sequence=1 if last is None else last.sequence + 1,
                kind=command.kind,
                reason=command.reason,
                **fields,
            )
            session.add(a)
            session.flush()
            _audit(
                session,
                business,
                actor,
                "transaction." + command.kind,
                a.id,
                correlation,
            )
            _outbox(session, business, "transaction.adjusted", a.id)
            return _adjustment(a)

    def adjustments(self, actor, transaction_id):
        with self.sessions.begin() as session:
            business = _scoped_business_id(
                session, actor, FinancialTransaction, transaction_id
            )
            _authorize(session, actor, business)
            return [
                _adjustment(a)
                for a in session.scalars(
                    select(Adjustment)
                    .where(
                        Adjustment.transaction_id == transaction_id,
                        Adjustment.business_id == business,
                    )
                    .order_by(Adjustment.sequence)
                )
            ]

    def transactions(self, actor, business, start, end, limit, offset):
        if not 1 <= limit <= 100 or not 0 <= offset <= 10000:
            raise DomainError("Pagination is outside supported bounds.")
        with self.sessions.begin() as session:
            b = _authorize(session, actor, business)
            low, high = period_bounds(start, end, b.timezone)
            view = _effective_view(business)
            rows = session.execute(
                select(view)
                .where(
                    view.c.occurred_at >= low,
                    view.c.occurred_at < high,
                    view.c.currency == b.base_currency,
                )
                .order_by(view.c.occurred_at.desc(), view.c.id)
                .limit(limit)
                .offset(offset)
            ).mappings()
            return [dict(row, amount=_amount(row["amount"])) for row in rows]

    def summary(self, actor, business, start: date, end: date):
        with self.sessions.begin() as session:
            b = _authorize(session, actor, business)
            return _summary(session, b, start, end)

    def overview(self, actor, business, period, as_of=None):
        with self.sessions.begin() as session:
            b = _authorize(session, actor, business)
            today = self.clock().astimezone(ZoneInfo(b.timezone)).date()
            as_of = as_of or today
            if as_of > today or as_of < date(1900, 1, 2):
                raise DomainError("Choose a supported local date no later than today.")
            start, end = calendar_period(period, as_of)
            rows = _report_rows(session, b, start, end)
            by_day = {row.day: row for row in rows}
            daily = []
            for offset in range((end - start).days):
                day = start + timedelta(days=offset)
                row = by_day.get(day)
                daily.append(
                    {"day": day, **_figures(row.income, row.expenses, row.count)}
                    if row
                    else {"day": day, **_figures(Decimal(0), Decimal(0), 0)}
                )
            return {
                "period": period,
                "as_of": as_of,
                "summary": _report_summary(b, start, end, rows),
                "daily": daily,
            }

    def reconciliation(self, actor, transaction_id):
        """One authorized snapshot of original, latest effective version and audit trail."""
        with self.sessions.begin() as session:
            business = _scoped_business_id(
                session, actor, FinancialTransaction, transaction_id
            )
            _authorize(session, actor, business)
            transaction = session.scalar(
                select(FinancialTransaction).where(
                    FinancialTransaction.id == transaction_id,
                    FinancialTransaction.business_id == business,
                )
            )
            history = list(
                session.scalars(
                    select(Adjustment)
                    .where(
                        Adjustment.transaction_id == transaction_id,
                        Adjustment.business_id == business,
                    )
                    .order_by(Adjustment.sequence)
                )
            )
            latest = history[-1] if history else None
            effective = _transaction(transaction)
            if latest is not None:
                if latest.kind == "void":
                    effective = None
                else:
                    effective.update(
                        {
                            "direction": latest.direction,
                            "amount": _amount(latest.amount),
                            "currency": latest.currency,
                            "occurred_at": latest.occurred_at,
                            "time_precision": "timestamp",
                            "description": latest.description,
                        }
                    )
            return {
                "original": _transaction(transaction),
                "effective": effective,
                "state": "voided"
                if effective is None
                else "corrected"
                if latest
                else "original",
                "revision": latest.sequence if latest else 0,
                "adjustments": [_adjustment(item) for item in history],
            }
