from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest

from amka.application.capture import (
    ExtractionUnavailable,
    LocalExtractor,
    control_command,
    explicit_amount,
    grounded_fields,
)
from amka.application.contracts import ExtractionCandidate
from amka.infrastructure.extraction.openai import OpenAIExtractor

TODAY = date(2026, 12, 30)


@pytest.mark.parametrize(
    ("text", "direction", "amount", "desc"),
    [
        ("I sold goods worth R250 today", "income", "250.0000", "goods"),
        ("I spent R50.25 on transport yesterday", "expense", "50.2500", "transport"),
    ],
)
def test_grounded_local_capture_preserves_exact_money_and_dates(
    text, direction, amount, desc
):
    candidate = LocalExtractor().interpret(text, "en-ZA", TODAY)
    fields, missing = grounded_fields(candidate, text, TODAY)
    assert (
        missing is None
        and fields["direction"] == direction
        and fields["amount"] == amount
        and fields["description"] == desc
    )


@pytest.mark.parametrize(
    "text",
    [
        "paid R10 and R20 today",
        "spent R1,000 today",
        "paid R1.12345 today",
        "paid -R25 today",
        "paid R25 plus $5 today",
        "paid R25 for 3 items today",
    ],
)
def test_ambiguous_or_invalid_amounts_not_guessed(text):
    assert explicit_amount(text) is None


def test_controls_never_model_generated_or_free_text_confirmation():
    ref = uuid4()
    assert control_command(f"CONFIRM {ref}").action == "confirm"
    assert control_command(f"CONFIRM {ref} and change amount").action == "invalid"
    assert control_command("yes") is None
    assert control_command(f"ANSWER {ref} R20").answer == "R20"


def test_provider_request_strict_nonstored_and_tool_free():
    expected = ExtractionCandidate(
        intent="record_transaction",
        direction="expense",
        amount="25",
        currency="ZAR",
        occurred_at=TODAY,
        description="transport",
        confidence=0.92,
        missing_fields=[],
        needs_clarification=False,
    )
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            status="completed", output_text=expected.model_dump_json()
        )

    adapter = OpenAIExtractor(
        SimpleNamespace(responses=SimpleNamespace(create=create)),
        "approved-synthetic-model",
    )
    assert adapter.interpret("spent R25 on transport today", "en-ZA", TODAY) == expected
    request = calls[0]
    assert (
        request["store"] is False
        and request["tools"] == []
        and request["text"]["format"]["strict"] is True
    )
    assert request["max_output_tokens"] == 500
    assert (
        request["input"][0]["role"] == "developer"
        and request["input"][1]["role"] == "user"
    )


@pytest.mark.parametrize(
    ("status", "result"),
    [("incomplete", "{}"), ("completed", ""), ("completed", '{"command":"confirm"}')],
)
def test_provider_refusal_and_malformed_output_fail_closed(status, result):
    client = SimpleNamespace(
        responses=SimpleNamespace(
            create=lambda **_: SimpleNamespace(status=status, output_text=result)
        )
    )
    with pytest.raises(ExtractionUnavailable):
        OpenAIExtractor(client, "synthetic-model").interpret("text", "en-ZA", TODAY)


def test_paid_me_not_assumed_to_be_expense():
    from amka.application.capture import explicit_direction

    assert explicit_direction("Client paid me R25 today") == "income"
    assert explicit_direction("I paid R25 today") == "expense"
    assert explicit_direction("Client paid R25 today") is None
