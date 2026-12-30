"""Identity and privacy contracts, not a substitute for reviewed privacy notices."""

import os
import re
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from pydantic import Field, StrictStr, field_validator

from amka.application.contracts import StrictModel

PURPOSE = "service_notice"
WHATSAPP_PURPOSE = "whatsapp_contact"
AI_PURPOSE = "ai_transaction_extraction"


class AuthenticationRequired(Exception):
    pass


class EnrollmentRequired(Exception):
    pass


class ConsentRequired(Exception):
    pass


class EnrollmentClosed(Exception):
    pass


@dataclass(frozen=True)
class PrivacyPolicy:
    version: str
    notice_url: str
    enrollment_enabled: bool = False
    whatsapp_opt_in_enabled: bool = False
    ai_opt_in_enabled: bool = False

    def __post_init__(self):
        from urllib.parse import urlsplit

        parts = urlsplit(self.notice_url)
        if (
            not re.fullmatch(r"[A-Za-z0-9._-]{1,40}", self.version)
            or parts.scheme != "https"
            or not parts.hostname
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
            or (
                (
                    self.enrollment_enabled
                    or self.whatsapp_opt_in_enabled
                    or self.ai_opt_in_enabled
                )
                and self.version.lower().startswith("draft")
            )
        ):
            raise ValueError(
                "An explicit reviewed notice version and HTTPS URL are required."
            )

    @classmethod
    def from_environment(cls):
        version = os.getenv("AMKA_PRIVACY_NOTICE_VERSION")
        url = os.getenv("AMKA_PRIVACY_NOTICE_URL")
        enabled = os.getenv("AMKA_ENABLE_ENROLLMENT", "false")
        whatsapp = os.getenv("AMKA_ENABLE_WHATSAPP_OPT_IN", "false")
        ai = os.getenv("AMKA_ENABLE_AI_OPT_IN", "false")
        if any(value not in ("true", "false") for value in (enabled, whatsapp, ai)):
            raise ValueError("Enrollment and opt-in flags must be true or false.")
        if not version and not url and enabled == whatsapp == ai == "false":
            return None
        if not version or not url:
            raise ValueError("Configure a privacy notice version and URL together.")
        return cls(version, url, enabled == "true", whatsapp == "true", ai == "true")


class AcknowledgeInput(StrictModel):
    notice_version: StrictStr = Field(min_length=1, max_length=40)
    acknowledged: Literal[True]

    @field_validator("acknowledged", mode="before")
    @classmethod
    def must_be_explicit(cls, value):
        if value is not True:
            raise ValueError("Explicit acknowledgement is required.")
        return value


class EnrollmentInput(AcknowledgeInput):
    preferred_locale: Literal["en-ZA", "zu-ZA", "xh-ZA"] = "en-ZA"


class WhatsAppConsentInput(StrictModel):
    notice_version: StrictStr = Field(min_length=1, max_length=40)
    consented: Literal[True]

    @field_validator("consented", mode="before")
    @classmethod
    def must_be_explicit(cls, value):
        if value is not True:
            raise ValueError("Separate opt-in is required.")
        return value


class MemberRoleInput(StrictModel):
    role: Literal["viewer", "editor"]


class BusinessInput(StrictModel):
    display_name: StrictStr = Field(min_length=1, max_length=120)
    business_type: StrictStr = Field(min_length=1, max_length=80)


class InviteInput(StrictModel):
    recipient_id: UUID
    role: Literal["viewer", "editor"]


class RedeemInput(StrictModel):
    token: StrictStr = Field(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$")
