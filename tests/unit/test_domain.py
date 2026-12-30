from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from amka.application.contracts import ExtractionCandidate, ProposalInput
from amka.domain.ledger import (
    Direction,
    DomainError,
    EffectiveEntry,
    money,
    period_bounds,
    summarize,
)


@pytest.mark.parametrize(
    "amount",
    [
        150.0,
        "0",
        "-1",
        "1e2",
        "1.00001",
        "1000000000000000",
        "NaN",
        Decimal("Infinity"),
        Decimal("1.00001"),
    ],
)
def test_money_rejects_invalid_or_rounded_values(amount):
    with pytest.raises(DomainError):
        money(amount)


def test_exact_decimal_money_and_reconciled_summary():
    start, end = period_bounds(
        date(2026, 12, 29), date(2026, 12, 30), "Africa/Johannesburg"
    )
    entries = [
        EffectiveEntry(Direction.INCOME, money("150"), "ZAR", start),
        EffectiveEntry(Direction.EXPENSE, money("40"), "ZAR", start),
        EffectiveEntry(Direction.INCOME, money("10"), "ZAR", start, True),
        EffectiveEntry(Direction.INCOME, money("25"), "ZAR", end),
    ]
    s = summarize(entries, start, end, "ZAR")
    assert s.income == Decimal("150.0000")
    assert s.expenses == Decimal("40.0000")
    assert s.net == Decimal("110.0000")
    assert s.count == 2
    assert not summarize([], start, end, "ZAR").has_records


def test_timezone_boundaries_and_currency():
    lo, hi = period_bounds(
        date(2026, 12, 29), date(2026, 12, 30), "Africa/Johannesburg"
    )
    assert lo == datetime(2026, 12, 28, 22, tzinfo=UTC)
    assert hi == datetime(2026, 12, 29, 22, tzinfo=UTC)
    with pytest.raises(DomainError):
        summarize(
            [EffectiveEntry(Direction.INCOME, money("1"), "USD", lo)], lo, hi, "ZAR"
        )
    with pytest.raises(DomainError):
        period_bounds(date(2026, 12, 30), date(2026, 12, 29), "Africa/Johannesburg")


def candidate(**override):
    values = {
        "intent": "record_transaction",
        "direction": "income",
        "amount": "150.00",
        "currency": "ZAR",
        "occurred_at": "2026-12-29",
        "description": "Sales",
        "confidence": 0.92,
        "missing_fields": [],
        "needs_clarification": False,
    }
    return ExtractionCandidate.model_validate(values | override)


def test_ai_candidate_is_strict_and_requires_complete_fields():
    assert candidate().ready_for_proposal(min_confidence=0.9)
    assert not candidate(confidence=0.6).ready_for_proposal(min_confidence=0.9)
    assert not candidate(needs_clarification=True).ready_for_proposal(
        min_confidence=0.9
    )
    assert not candidate(amount=None, missing_fields=["amount"]).ready_for_proposal(
        min_confidence=0.9
    )
    with pytest.raises(ValidationError):
        candidate(amount=150.0)
    with pytest.raises(ValidationError):
        candidate(commit_ledger=True)
    with pytest.raises(ValidationError):
        candidate(currency="USD")
    with pytest.raises(ValidationError):
        candidate(occurred_at=1760000000)
    with pytest.raises(ValidationError):
        candidate(confidence=1.5)


def test_proposal_requires_explicit_aware_timestamp_and_string_amount():
    values = {
        "direction": "income",
        "amount": "150",
        "currency": "ZAR",
        "occurred_at": "2026-12-29T00:00:00+02:00",
        "description": "Sales",
    }
    assert ProposalInput.model_validate(values).occurred_at == datetime(
        2026, 12, 28, 22, tzinfo=UTC
    )
    for override in [
        {"occurred_at": "2026-12-29T00:00:00"},
        {"occurred_at": 1760000000},
        {"occurred_at": "1760000000"},
        {"amount": 150},
        {"description": " "},
    ]:
        with pytest.raises(ValidationError):
            ProposalInput.model_validate(values | override)
