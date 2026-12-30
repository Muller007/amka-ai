"""Explicit calendar periods; never interpret a free-form model output as report authority."""

import re
from datetime import date, timedelta
from typing import Literal

Period = Literal["today", "yesterday", "week", "month"]
REPORT_COMMAND = re.compile(r"SUMMARY (TODAY|YESTERDAY|WEEK|MONTH)", re.IGNORECASE)


def calendar_period(period: Period, as_of: date) -> tuple[date, date]:
    """Local inclusive start, exclusive end; week/month are to-date (Monday first)."""
    if period == "yesterday":
        return as_of - timedelta(days=1), as_of
    if period == "today":
        start = as_of
    elif period == "week":
        start = as_of - timedelta(days=as_of.weekday())
    elif period == "month":
        start = as_of.replace(day=1)
    else:
        raise ValueError("Unsupported calendar period.")
    return start, as_of + timedelta(days=1)


def report_command(body: str, reference_date: date) -> tuple[date, date] | None:
    match = REPORT_COMMAND.fullmatch(body.strip())
    return calendar_period(match.group(1).lower(), reference_date) if match else None
