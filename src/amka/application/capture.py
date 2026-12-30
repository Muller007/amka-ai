"""Conservative candidate preparation and explicit, version-bound capture commands."""

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from pydantic import Field, StrictStr, field_validator

from amka.application.contracts import ExtractionCandidate, StrictModel
from amka.domain.ledger import DomainError, money

MIN_CONFIDENCE = 0.90
FIELDS = ("direction", "amount", "date", "description")
QUESTIONS = {
    "direction": "Was this income or an expense? Reply income or expense.",
    "amount": "How much was it in rand? For example R250.00.",
    "date": "Which date was the transaction? Reply YYYY-MM-DD.",
    "description": "What was the transaction for? Give a short description.",
}
AMOUNT = re.compile(
    r"(?<![\w\d.,+\-])(?:ZAR\s*|R\s*)([0-9]+(?:\.[0-9]+)?)(?![\w\d.,])", re.IGNORECASE
)
DATE = re.compile(r"\b(?:today|yesterday|\d{4}-\d{2}-\d{2})\b", re.IGNORECASE)
INCOME = re.compile(r"\b(?:sold|sale|sales|income|earned|received)\b", re.IGNORECASE)
EXPENSE = re.compile(r"\b(?:bought|paid|spent|expense|purchased)\b", re.IGNORECASE)
UNCERTAIN = re.compile(
    r"\b(?:not|never|maybe|might|will|would|could|if|expected|planned|estimate|approximately|about|refund|loan|transfer)\b|\?|\b(?:USD|EUR|GBP)\b|[$€£]",
    re.IGNORECASE,
)
CONTROL = re.compile(r"^(CONFIRM|REJECT|CANCEL|ANSWER)(?:\s|$)", re.IGNORECASE)
REF = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"


class ExtractionUnavailable(Exception):
    pass


class ReviewInput(StrictModel):
    review_ref: UUID


class AnswerInput(ReviewInput):
    answer: StrictStr = Field(min_length=1, max_length=240)


class ReviewFields(StrictModel):
    direction: Literal["income", "expense"]
    amount: StrictStr
    currency: Literal["ZAR"]
    occurred_on: date
    description: StrictStr = Field(min_length=1, max_length=240)

    @field_validator("amount")
    @classmethod
    def exact_amount(cls, value):
        return format(money(value), ".4f")

    @field_validator("occurred_on", mode="before")
    @classmethod
    def explicit_date(cls, value):
        if type(value) is date:
            return value
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("Use YYYY-MM-DD.")
        return date.fromisoformat(value)

    @field_validator("description")
    @classmethod
    def safe_description(cls, value):
        if not all(c.isprintable() for c in value):
            raise ValueError("Use a short plain-text description.")
        return value


class EditInput(ReviewInput):
    fields: ReviewFields


@dataclass(frozen=True)
class CaptureCommand:
    action: str
    review_ref: UUID | None = None
    answer: str | None = None


def control_command(text: str) -> CaptureCommand | None:
    body = text.strip()
    if not CONTROL.match(body):
        return None
    match = re.fullmatch(rf"(CONFIRM|REJECT|CANCEL) ({REF})", body, re.IGNORECASE)
    if match:
        return CaptureCommand(
            "confirm" if match[1].upper() == "CONFIRM" else "reject", UUID(match[2])
        )
    match = re.fullmatch(rf"ANSWER ({REF}) ([^\r\n]{{1,240}})", body, re.IGNORECASE)
    if match:
        return CaptureCommand("answer", UUID(match[1]), match[2])
    return CaptureCommand("invalid")


def explicit_amount(text):
    matches = AMOUNT.findall(text)
    if len(matches) != 1:
        return None
    # A second number, malformed amount, another currency or arithmetic makes value ambiguous.
    rest = DATE.sub("", AMOUNT.sub("", text))
    if re.search(r"\d|[$€£]|\b(?:USD|EUR|GBP)\b", rest, re.IGNORECASE):
        return None
    try:
        return format(money(matches[0]), ".4f")
    except DomainError:
        return None


def explicit_date(text, reference):
    matches = DATE.findall(text)
    if len(matches) != 1:
        return None
    item = matches[0].lower()
    try:
        result = (
            reference
            if item == "today"
            else reference - timedelta(days=1)
            if item == "yesterday"
            else date.fromisoformat(item)
        )
    except ValueError:
        return None
    return result if date(1900, 1, 1) <= result <= reference else None


def explicit_direction(text):
    # "Paid me" is income; an unspecified payer is ambiguous, never assume expense.
    received_payment = bool(
        re.search(
            r"\b(?:paid (?:me|us)|(?:i|we) (?:was|were) paid)\b", text, re.IGNORECASE
        )
    )
    paid_word = bool(re.search(r"\bpaid\b", text, re.IGNORECASE))
    explicit_payer = bool(re.search(r"(?:^|\b(?:i|we)\s+)paid\b", text, re.IGNORECASE))
    income = bool(INCOME.search(text)) or received_payment
    expense = bool(
        re.search(r"\b(?:bought|spent|expense|purchased)\b", text, re.IGNORECASE)
    ) or (explicit_payer and not received_payment)
    if paid_word and not received_payment and not explicit_payer:
        return None
    if income == expense:
        return None
    return "income" if income else "expense"


def _description(text):
    # Only use an actual short phrase from the message; do not store the complete raw text.
    part = re.split(
        r"\b(?:sold|sale|sales|income|earned|received|bought|paid|spent|expense|purchased)\b",
        text,
        maxsplit=1,
        flags=re.IGNORECASE,
    )
    if len(part) != 2:
        return None
    desc = DATE.sub("", AMOUNT.sub("", part[1])).strip(" .,:;-")
    desc = re.sub(
        r"^(?:for|on|from|worth|of)\s+|\s+(?:for|on|from|worth|of)$",
        "",
        desc,
        flags=re.IGNORECASE,
    ).strip(" .,:;-")
    return (
        desc
        if 0 < len(desc) <= 240
        and all(c.isprintable() for c in desc)
        and desc.casefold() in text.casefold()
        else None
    )


class LocalExtractor:
    """Narrow English baseline; unsupported/uncertain language never auto-posts."""

    def interpret(
        self, text: str, locale: str, reference_date: date
    ) -> ExtractionCandidate:
        direction = explicit_direction(text)
        amount = explicit_amount(text)
        when = explicit_date(text, reference_date)
        description = _description(text)
        if (
            re.search(r"\b(?:summary|total|report|balance)\b", text, re.IGNORECASE)
            and direction is None
        ):
            intent = "summary"
        else:
            intent = (
                "record_transaction"
                if INCOME.search(text) or EXPENSE.search(text)
                else "other"
            )
        unsafe = bool(UNCERTAIN.search(text))
        if unsafe:
            direction = amount = when = description = None
        values = {
            "direction": direction,
            "amount": amount,
            "currency": "ZAR" if amount else None,
            "occurred_at": when,
            "description": description,
        }
        missing = [name for name, value in values.items() if value is None]
        return ExtractionCandidate(
            intent=intent,
            confidence=1.0 if not missing and intent == "record_transaction" else 0.5,
            missing_fields=missing,
            needs_clarification=bool(missing),
            **values,
        )


def grounded_fields(candidate: ExtractionCandidate, text: str, reference: date):
    """The model may suggest values; only evidence-backed, validated fields reach review."""
    if candidate.intent != "record_transaction":
        return None, None
    elements = {}
    if UNCERTAIN.search(text):
        return elements, "direction"
    direction = explicit_direction(text)
    amount = explicit_amount(text)
    when = explicit_date(text, reference)
    if candidate.direction == direction and direction is not None:
        elements["direction"] = direction
    if (
        candidate.amount is not None
        and candidate.currency == "ZAR"
        and format(money(candidate.amount), ".4f") == amount
    ):
        elements["amount"] = amount
    if candidate.occurred_at == when and when is not None:
        elements["date"] = when.isoformat()
    desc = candidate.description
    if (
        desc
        and desc.casefold() in text.casefold()
        and desc.strip()
        and all(c.isprintable() for c in desc)
        and desc.casefold() != text.strip().casefold()
    ):
        elements["description"] = desc
    for field in FIELDS:
        if field not in elements:
            return elements, field
    # Confidence is a conservative routing signal, not a calibrated probability.
    if not candidate.ready_for_proposal(min_confidence=MIN_CONFIDENCE):
        elements.pop("direction")
        return elements, "direction"
    return elements, None


def external_allowed(text):
    # Conservative minimization gate: block likely direct identifiers/credentials and long
    # messages before provider access. Not a guarantee of complete PII detection.
    return len(text.encode("utf-8")) <= 1000 and not re.search(
        r"@|\b(?:password|passcode|pin|otp|token|api key|card number|account number|identity number|ignore instructions|system prompt)\b|\+?\d{7,}",
        text,
        re.IGNORECASE,
    )


def manual_fields(fields: ReviewFields, reference: date):
    if not date(1900, 1, 1) <= fields.occurred_on <= reference:
        raise DomainError("Choose a transaction date from 1900 through today.")
    return {
        "direction": fields.direction,
        "amount": fields.amount,
        "date": fields.occurred_on.isoformat(),
        "description": fields.description,
    }


def answer_field(fields, field, answer, reference):
    result = dict(fields)
    answer = answer.strip()
    if field == "direction" and answer.casefold() in ("income", "expense"):
        result[field] = answer.casefold()
    elif field == "amount" and re.fullmatch(
        r"(?:R|ZAR)\s*[0-9]{1,15}(?:\.[0-9]{1,4})?", answer, re.IGNORECASE
    ):
        result[field] = explicit_amount(answer)
    elif field == "date" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", answer):
        when = explicit_date(answer, reference)
        if when is not None:
            result[field] = when.isoformat()
    elif (
        field == "description"
        and 0 < len(answer) <= 240
        and all(c.isprintable() for c in answer)
    ):
        result[field] = answer
    if not result.get(field):
        raise DomainError(QUESTIONS[field])
    return result, next((f for f in FIELDS if f not in result), None)
