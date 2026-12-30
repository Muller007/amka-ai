"""Candidate-only AI boundary; strict inputs never establish financial truth."""

import re
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator

from amka.domain.ledger import Direction, money, utc_time


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ExtractionCandidate(StrictModel):
    intent: Literal["record_transaction", "summary", "other"]
    direction: Direction | None = None
    amount: StrictStr | None = None
    currency: Literal["ZAR"] | None = None
    occurred_at: date | None = None
    description: StrictStr | None = Field(default=None, max_length=240)
    category_candidate: StrictStr | None = Field(default=None, max_length=80)
    confidence: float = Field(ge=0, le=1, strict=True, allow_inf_nan=False)
    missing_fields: list[
        Literal["direction", "amount", "currency", "occurred_at", "description"]
    ]
    needs_clarification: bool = Field(strict=True)

    @field_validator("occurred_at", mode="before")
    @classmethod
    def require_iso_date(cls, value):
        if value is None or type(value) is date:
            return value
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("Use an ISO local date.")
        return date.fromisoformat(value)

    @field_validator("amount")
    @classmethod
    def validate_amount(cls, value):
        if value is not None:
            money(value)
        return value

    def ready_for_proposal(self, *, min_confidence: float) -> bool:
        if not 0 <= min_confidence <= 1:
            raise ValueError("Confidence policy must be between zero and one.")
        return (
            self.intent == "record_transaction"
            and self.confidence >= min_confidence
            and not self.needs_clarification
            and not self.missing_fields
            and self.direction is not None
            and self.amount is not None
            and self.currency is not None
            and self.occurred_at is not None
            and bool(self.description)
        )


class ProposalInput(StrictModel):
    direction: Direction
    amount: StrictStr
    currency: Literal["ZAR"]
    occurred_at: datetime
    description: StrictStr = Field(min_length=1, max_length=240)

    @field_validator("amount")
    @classmethod
    def validate_amount(cls, value):
        money(value)
        return value

    @field_validator("occurred_at", mode="before")
    @classmethod
    def require_iso_timestamp(cls, value):
        if isinstance(value, datetime):
            return value
        if not isinstance(value, str) or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})",
            value,
        ):
            raise ValueError("Use an ISO timestamp including timezone.")
        return datetime.fromisoformat(value)

    @field_validator("occurred_at")
    @classmethod
    def validate_timestamp(cls, value):
        return utc_time(value)


class AdjustmentInput(StrictModel):
    kind: Literal["correct", "void"]
    reason: StrictStr = Field(min_length=1, max_length=240)
    replacement: ProposalInput | None = None
    expected_revision: int | None = Field(default=None, strict=True, ge=0)
