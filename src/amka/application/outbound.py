"""Provider-neutral reply contracts. Destinations and message bodies are transient."""

from dataclasses import dataclass, field
from datetime import datetime


class ProviderUnavailable(Exception):
    """Read/lookup failed; retrying a read cannot duplicate a send."""


class ProviderRejected(Exception):
    """Definitive rejection, not an ambiguous send result."""


class ProviderRateLimited(Exception):
    """The provider definitively did not process this send."""


class ProviderUncertain(Exception):
    """The provider could have accepted a send. Never automatically resend."""


@dataclass(frozen=True)
class InboundOrigin:
    sid: str
    account: str
    sender: str = field(repr=False)
    receiver: str = field(repr=False)
    created_at: datetime
    direction: str


@dataclass(frozen=True)
class SendReceipt:
    sid: str
    state: str  # provider-accepted, delivered/read, or definitively failed


@dataclass(frozen=True)
class Reply:
    destination: str = field(repr=False)
    body: str = field(repr=False)
    validity_seconds: int
