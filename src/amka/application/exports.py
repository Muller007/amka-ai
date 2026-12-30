"""Bounded owner-authorized financial export contract (no external delivery)."""

import csv
import io
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, localcontext
from zoneinfo import ZoneInfo

from pydantic import field_validator

from amka.application.contracts import StrictModel
from amka.domain.ledger import DomainError

MAX_ROWS = 2000
MAX_BYTES = 512 * 1024
DISCLAIMER = (
    "Confirmed effective records only; missing records mean unknown activity. "
    "Net recorded movement is not a bank balance, accounting profit or taxable profit."
)


class ExportUnavailable(Exception):
    pass


class ExportLimited(Exception):
    pass


class ExportTooLarge(Exception):
    pass


class ExportInput(StrictModel):
    start: date
    end: date

    @field_validator("start", "end", mode="before")
    @classmethod
    def require_local_date(cls, value):
        if type(value) is date:
            return value
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("Use an ISO local date.")
        return date.fromisoformat(value)


def validate_period(command: ExportInput, local_today: date):
    if not date(1900, 1, 1) <= command.start < command.end:
        raise DomainError("Choose a valid inclusive start and exclusive end.")
    if (command.end - command.start).days > 366:
        raise DomainError("Export at most 366 days at a time.")
    if command.end > local_today + timedelta(days=1):
        raise DomainError("Export cannot include future local dates.")


def spreadsheet_text(value: str) -> str:
    # Quote every untrusted description as literal text. CSV quoting alone is
    # insufficient; spreadsheet formula syntax can follow whitespace/control characters.
    return "'" + value.replace("\r", " ").replace("\n", " ").replace("\t", " ").replace(
        "\x00", ""
    )


def render_csv(rows, start: date, end: date, timezone: str, generated_at: datetime):
    """One bounded, consistent snapshot; summary is derived from the exact exported rows."""
    if len(rows) > MAX_ROWS:
        raise ExportTooLarge()
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writerow(
        [
            "row_type",
            "period_start",
            "period_end_exclusive",
            "timezone",
            "generated_at_utc",
            "transaction_id",
            "occurred_at_local",
            "time_precision",
            "direction",
            "amount",
            "currency",
            "description_text",
            "source",
            "confirmed_count",
            "has_records",
            "recorded_income",
            "recorded_expenses",
            "net_recorded_movement",
            "caveat",
        ]
    )
    with localcontext() as context:
        context.prec = 60
        income = sum((r.amount for r in rows if r.direction == "income"), Decimal(0))
        expenses = sum((r.amount for r in rows if r.direction == "expense"), Decimal(0))
        prefix = [
            start.isoformat(),
            end.isoformat(),
            timezone,
            generated_at.astimezone(UTC).isoformat(),
        ]
        digits = lambda value: format(value, ".4f") if rows else ""
        writer.writerow(
            [
                "summary",
                *prefix,
                "",
                "",
                "",
                "",
                "",
                "ZAR",
                "",
                "",
                len(rows),
                "true" if rows else "false",
                digits(income),
                digits(expenses),
                digits(income - expenses),
                DISCLAIMER,
            ]
        )
        zone = ZoneInfo(timezone)
        for row in rows:
            occurred = row.occurred_at.astimezone(zone)
            timestamp = (
                occurred.date().isoformat()
                if row.time_precision == "date"
                else occurred.isoformat()
            )
            writer.writerow(
                [
                    "transaction",
                    *prefix,
                    str(row.id),
                    timestamp,
                    row.time_precision,
                    row.direction,
                    format(row.amount, ".4f"),
                    row.currency,
                    spreadsheet_text(row.description),
                    row.source,
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                ]
            )
    payload = stream.getvalue().encode("utf-8")
    if len(payload) > MAX_BYTES:
        raise ExportTooLarge()
    return payload
