"""Twilio ingress: validate all fields with the official SDK before trusting any."""

import base64
import binascii
import hashlib
import hmac
import os
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlsplit

from twilio.request_validator import RequestValidator

from amka.application.messaging import (
    VerifiedInbound,
    WebhookMalformed,
    WebhookRejected,
    WebhookTooLarge,
)

WEBHOOK_PATH = "/api/v1/webhooks/whatsapp/twilio"
MAX_WEBHOOK_BYTES = 16384
MAX_TEXT_BYTES = 4096
PHONE = re.compile(r"\+[1-9][0-9]{6,14}")
ACCOUNT = re.compile(r"AC[0-9a-fA-F]{32}")
MESSAGE = re.compile(r"(?:SM|MM)[0-9a-fA-F]{32}")


def _key(value):
    try:
        decoded = base64.b64decode(value, altchars=b"-_", validate=True)
    except (ValueError, TypeError, binascii.Error):
        raise ValueError("Configure valid base64 messaging keys.") from None
    if len(decoded) != 32:
        raise ValueError("Messaging keys must contain exactly 32 random bytes.")
    return decoded


@dataclass(frozen=True)
class TwilioSettings:
    webhook_url: str
    account_sid: str
    receiver: str = field(repr=False)
    auth_token: str = field(repr=False)
    subject_key: bytes = field(repr=False)
    payload_key: bytes = field(repr=False)
    payload_key_id: str = "v1"

    def __post_init__(self):
        parts = urlsplit(self.webhook_url)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
            or parts.path != WEBHOOK_PATH
            or not ACCOUNT.fullmatch(self.account_sid)
            or not re.fullmatch(r"whatsapp:\+[1-9][0-9]{6,14}", self.receiver)
            or not re.fullmatch(r"[0-9a-fA-F]{32}", self.auth_token)
            or len(self.subject_key) != 32
            or len(self.payload_key) != 32
            or hmac.compare_digest(self.subject_key, self.payload_key)
            or not re.fullmatch(r"[A-Za-z0-9._-]{1,40}", self.payload_key_id)
        ):
            raise ValueError("Invalid or incomplete WhatsApp ingress configuration.")

    @classmethod
    def from_environment(cls):
        flag = os.getenv("AMKA_ENABLE_WHATSAPP_INGRESS", "false")
        if flag not in ("true", "false"):
            raise ValueError("AMKA_ENABLE_WHATSAPP_INGRESS must be true or false.")
        if flag == "false":
            return None
        names = (
            "AMKA_TWILIO_WEBHOOK_URL",
            "AMKA_TWILIO_ACCOUNT_SID",
            "AMKA_TWILIO_WHATSAPP_RECEIVER",
            "AMKA_TWILIO_AUTH_TOKEN",
            "AMKA_WHATSAPP_SUBJECT_KEY",
            "AMKA_WHATSAPP_PAYLOAD_KEY",
            "AMKA_WHATSAPP_PAYLOAD_KEY_ID",
        )
        values = [os.getenv(name) for name in names]
        if not all(values):
            raise ValueError("All WhatsApp ingress settings are required when enabled.")
        return cls(*values[:4], _key(values[4]), _key(values[5]), values[6])


class TwilioGateway:
    provider = "twilio"

    def __init__(self, settings: TwilioSettings):
        self.settings = settings
        self.validator = RequestValidator(settings.auth_token)

    def subject_hash(self, phone: str) -> str:
        if not PHONE.fullmatch(phone):
            raise WebhookMalformed()
        # Deployment-specific namespace; a change of sender/account/key requires reviewed relinking.
        message = f"amka:whatsapp:subject:v1\x00{self.settings.account_sid}\x00{self.settings.receiver}\x00{phone}"
        return hmac.new(
            self.settings.subject_key, message.encode(), hashlib.sha256
        ).hexdigest()

    def verify_form(self, raw: bytes, signature: str) -> VerifiedInbound:
        if len(raw) > MAX_WEBHOOK_BYTES:
            raise WebhookTooLarge()
        if not re.fullmatch(r"[A-Za-z0-9+/]{27}=", signature):
            raise WebhookRejected()
        try:
            form = raw.decode("utf-8", errors="strict")
            if re.search(r"%(?![A-Fa-f0-9]{2})", form):
                raise ValueError()
            items = parse_qsl(
                form,
                keep_blank_values=True,
                strict_parsing=True,
                encoding="utf-8",
                errors="strict",
                max_num_fields=96,
            )
            params = dict(items)
            # Twilio's SDK supports collections; reject ambiguous repeated parameters.
            if len(params) != len(items) or not all(
                re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", name) for name in params
            ):
                raise ValueError()
        except (UnicodeError, ValueError):
            raise WebhookMalformed() from None

        if not self.validator.validate(self.settings.webhook_url, params, signature):
            raise WebhookRejected()
        if (
            params.get("AccountSid") != self.settings.account_sid
            or params.get("To") != self.settings.receiver
        ):
            raise WebhookRejected()
        event_id = params.get("MessageSid", "")
        sender = params.get("From", "")
        body = params.get("Body", "")
        media = params.get("NumMedia", "")
        if (
            not MESSAGE.fullmatch(event_id)
            or not sender.startswith("whatsapp:")
            or not PHONE.fullmatch(sender.removeprefix("whatsapp:"))
            or not re.fullmatch(r"[0-9]{1,2}", media)
        ):
            raise WebhookMalformed()
        # Only plain text. No downloads, location, contact card, media, or interactive payload.
        unsupported = any(
            k.startswith(
                (
                    "MediaUrl",
                    "MediaContentType",
                    "Latitude",
                    "Longitude",
                    "Button",
                    "Interactive",
                    "Flow",
                    "Referral",
                )
            )
            for k in params
        )
        text_ok = (
            int(media) == 0
            and not unsupported
            and bool(body.strip())
            and len(body.encode("utf-8")) <= MAX_TEXT_BYTES
            and all(c.isprintable() or c in "\n\r\t" for c in body)
        )
        return VerifiedInbound(
            self.provider,
            event_id,
            self.subject_hash(sender.removeprefix("whatsapp:")),
            body if text_ok else "",
            text_ok,
        )
