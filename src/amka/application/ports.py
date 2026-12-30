"""Stable application boundaries. Identity verification and AI providers are adapters."""

from datetime import date
from typing import Protocol
from uuid import UUID

from amka.application.contracts import (
    AdjustmentInput,
    ExtractionCandidate,
    ProposalInput,
)


class NotFound(Exception):
    """Missing or inaccessible resource; intentionally indistinguishable."""


class Forbidden(Exception):
    pass


class Conflict(Exception):
    pass


class ExtractionPort(Protocol):
    def interpret(
        self, text: str, locale: str, reference_date: date
    ) -> ExtractionCandidate: ...


class LedgerPort(Protocol):
    def me(self, actor: UUID) -> dict: ...
    def businesses(self, actor: UUID) -> list[dict]: ...
    def propose(
        self,
        actor: UUID,
        business: UUID,
        request_id: UUID,
        command: ProposalInput,
        correlation: UUID,
    ) -> dict: ...
    def confirm(self, actor: UUID, proposal: UUID, correlation: UUID) -> dict: ...
    def reject(self, actor: UUID, proposal: UUID, correlation: UUID) -> dict: ...
    def adjust(
        self,
        actor: UUID,
        transaction: UUID,
        request_id: UUID,
        command: AdjustmentInput,
        correlation: UUID,
    ) -> dict: ...
    def adjustments(self, actor: UUID, transaction: UUID) -> list[dict]: ...
    def transactions(
        self,
        actor: UUID,
        business: UUID,
        start: date,
        end: date,
        limit: int,
        offset: int,
    ) -> list[dict]: ...
    def summary(self, actor: UUID, business: UUID, start: date, end: date) -> dict: ...
