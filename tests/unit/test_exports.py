import csv
import io
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from amka.application.exports import (
    MAX_ROWS,
    ExportInput,
    ExportTooLarge,
    render_csv,
    validate_period,
)
from amka.domain.ledger import DomainError
from amka.infrastructure.database.exports import ExportSettings

DAY = date(2026, 12, 29)
END = date(2026, 12, 30)
NOW = datetime(2026, 12, 30, tzinfo=UTC)


def render(rows):
    return list(
        csv.DictReader(
            io.StringIO(render_csv(rows, DAY, END, "Africa/Johannesburg", NOW).decode())
        )
    )


def test_csv_empty_and_formula_safe_exact_decimal():
    assert render([])[0]["recorded_income"] == ""
    row = SimpleNamespace(
        id=uuid4(),
        occurred_at=NOW,
        direction="income",
        amount=Decimal("999999999999999.1234"),
        currency="ZAR",
        description="\t=1+2\r\nTest",
        source="web",
        time_precision="date",
    )
    result = render([row])
    assert result[0]["net_recorded_movement"] == "999999999999999.1234"
    assert result[1]["description_text"] == "' =1+2  Test"
    assert result[1]["occurred_at_local"] == "2026-12-30"
    with pytest.raises(ExportTooLarge):
        render([row] * (MAX_ROWS + 1))
    row.description = "é" * 300000
    with pytest.raises(ExportTooLarge):
        render([row])


def test_range_and_config_default_off(monkeypatch):
    monkeypatch.delenv("AMKA_ENABLE_EXPORTS", raising=False)
    assert ExportSettings.from_environment() is None
    monkeypatch.setenv("AMKA_ENABLE_EXPORTS", "true")
    monkeypatch.setenv("AMKA_EXPORT_ENCRYPTION_KEY", "invalid")
    with pytest.raises(ValueError):
        ExportSettings.from_environment()
    with pytest.raises(DomainError):
        validate_period(ExportInput(start=DAY, end=date(2028, 1, 1)), END)
    with pytest.raises(ValueError):
        ExportInput(start="2026-12-29T00:00:00Z", end=END)
