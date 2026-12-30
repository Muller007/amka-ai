"""Financial invariants. No web, ORM or provider dependencies."""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

SCALE = Decimal("0.0001")
MAX_AMOUNT = Decimal("999999999999999.9999")
CURRENCY = "ZAR"


class DomainError(ValueError):
    pass


class Direction(StrEnum):
    INCOME = "income"
    EXPENSE = "expense"


def money(value: str | Decimal) -> Decimal:
    """Strict, positive, exact NUMERIC(19,4) input. Never silently round."""
    if isinstance(value, str):
        if not re.fullmatch(r"[0-9]{1,15}(?:\.[0-9]{1,4})?", value):
            raise DomainError(
                "Use a positive decimal amount with up to four decimal places."
            )
        try:
            value = Decimal(value)
        except InvalidOperation as exc:
            raise DomainError("Invalid amount.") from exc
    if not isinstance(value, Decimal) or not value.is_finite():
        raise DomainError("Amount must be a finite decimal, never a float.")
    if value <= 0 or value > MAX_AMOUNT or value.as_tuple().exponent < -4:
        raise DomainError("Amount is outside supported decimal precision or range.")
    return value.quantize(SCALE)


def currency(value: str) -> str:
    if value != CURRENCY:
        raise DomainError("Only ZAR is supported in this baseline.")
    return value


def utc_time(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise DomainError("Timestamp must include a timezone.")
    return value.astimezone(UTC)


def period_bounds(start: date, end: date, timezone: str) -> tuple[datetime, datetime]:
    if end <= start or (end - start).days > 366:
        raise DomainError("Choose an end-exclusive period of 1 to 366 days.")
    try:
        zone = ZoneInfo(timezone)
    except ZoneInfoNotFoundError as exc:
        raise DomainError("Unsupported timezone.") from exc
    return (
        datetime.combine(start, time.min, zone).astimezone(UTC),
        datetime.combine(end, time.min, zone).astimezone(UTC),
    )


@dataclass(frozen=True)
class EffectiveEntry:
    direction: Direction
    amount: Decimal
    currency: str
    occurred_at: datetime
    voided: bool = False


@dataclass(frozen=True)
class Summary:
    income: Decimal
    expenses: Decimal
    net: Decimal
    count: int

    @property
    def has_records(self) -> bool:
        return self.count > 0


def summarize(
    entries: list[EffectiveEntry], start: datetime, end: datetime, code: str
) -> Summary:
    currency(code)
    start, end = utc_time(start), utc_time(end)
    if end <= start:
        raise DomainError("Invalid reporting range.")
    income = expenses = Decimal("0.0000")
    count = 0
    for entry in entries:
        if entry.voided or not start <= utc_time(entry.occurred_at) < end:
            continue
        if entry.currency != code:
            raise DomainError("Mixed currencies are not aggregated.")
        amount = money(entry.amount)
        if entry.direction == Direction.INCOME:
            income += amount
        elif entry.direction == Direction.EXPENSE:
            expenses += amount
        else:
            raise DomainError("Unknown transaction direction.")
        count += 1
    return Summary(income, expenses, income - expenses, count)
