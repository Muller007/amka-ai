"""Provider-neutral messaging contract. An inbound event cannot post a ledger entry."""

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from pydantic import Field, StrictStr

from amka.application.contracts import StrictModel


class WebhookRejected(Exception):
    """Missing or invalid provider signature or wrong destination/account."""


class WebhookMalformed(Exception):
    """Unsupported or malformed webhook envelope."""


class WebhookTooLarge(Exception):
    pass


class MessagingUnavailable(Exception):
    pass


class MessagingRateLimited(Exception):
    pass


class LinkInput(StrictModel):
    phone: StrictStr = Field(pattern=r"^\+[1-9][0-9]{6,14}$")
    business_id: UUID


class ContextInput(StrictModel):
    business_id: UUID


@dataclass(frozen=True)
class VerifiedInbound:
    provider: str
    event_id: str
    subject_hash: str = field(repr=False)
    body: str = field(repr=False)
    supported_text: bool = True


@dataclass(frozen=True)
class MessageWork:
    message_id: UUID
    lease_id: UUID
    user_id: UUID
    business_id: UUID
    body: str = field(repr=False)
    lease_until: datetime
    attempt: int = 1
