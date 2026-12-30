"""Twilio REST adapter with no automatic retries or message/credential logging."""

import logging
import os
import re

from twilio.base.exceptions import TwilioRestException
from twilio.http.http_client import TwilioHttpClient
from twilio.rest import Client

from amka.application.outbound import (
    InboundOrigin,
    ProviderRateLimited,
    ProviderRejected,
    ProviderUnavailable,
    ProviderUncertain,
    SendReceipt,
)
from amka.infrastructure.messaging.twilio import MESSAGE


def outbound_enabled():
    flag = os.getenv("AMKA_ENABLE_WHATSAPP_OUTBOUND", "false")
    if flag not in ("true", "false"):
        raise ValueError("AMKA_ENABLE_WHATSAPP_OUTBOUND must be true or false.")
    return flag == "true"


class TwilioOutbound:
    """Only sends to a destination resolved from the original verified event."""

    def __init__(self, gateway, client):
        self.gateway = gateway
        self.client = client

    @classmethod
    def from_environment(cls, gateway):
        if not outbound_enabled():
            return None
        key = os.getenv("AMKA_TWILIO_OUTBOUND_API_KEY", "")
        secret = os.getenv("AMKA_TWILIO_OUTBOUND_API_SECRET", "")
        if not re.fullmatch(r"SK[0-9a-fA-F]{32}", key) or not 16 <= len(secret) <= 256:
            raise ValueError(
                "Configure the approved outbound Twilio API key and secret."
            )
        # Separate credentials from webhook signing; disable sensitive SDK HTTP logs.
        logger = logging.getLogger("amka.twilio.outbound.private")
        logger.disabled = True
        http = TwilioHttpClient(timeout=8, max_retries=0, logger=logger)
        return cls(
            gateway,
            Client(key, secret, gateway.settings.account_sid, http_client=http),
        )

    def _fetch(self, sid):
        if not MESSAGE.fullmatch(sid):
            raise ProviderRejected()
        try:
            resource = self.client.messages(sid).fetch()
        except TwilioRestException as exc:
            if exc.status in (400, 401, 403, 404):
                raise ProviderRejected() from None
            raise ProviderUnavailable() from None
        except Exception:  # noqa: BLE001 - provider boundary; ambiguity must not trigger a resend.
            # Never log provider exception strings, request URLs, bodies or headers.
            raise ProviderUnavailable() from None
        if (
            resource.sid != sid
            or resource.account_sid != self.gateway.settings.account_sid
        ):
            raise ProviderRejected()
        return resource

    def origin(self, sid):
        message = self._fetch(sid)
        return InboundOrigin(
            message.sid,
            message.account_sid,
            message.from_,
            message.to,
            message.date_created,
            message.direction,
        )

    @staticmethod
    def _receipt(message):
        sid = message.sid
        if not isinstance(sid, str) or not MESSAGE.fullmatch(sid):
            raise ProviderUncertain()
        status = message.status
        if status in ("failed", "undelivered", "canceled"):
            state = "failed"
        elif status in ("delivered", "read"):
            state = status
        elif status in ("accepted", "scheduled", "queued", "sending", "sent"):
            state = "accepted"
        else:
            raise ProviderUncertain()
        return SendReceipt(sid, state)

    def send(self, reply):
        # The service authenticates the exact destination against the link hash.
        try:
            message = self.client.messages.create(
                from_=self.gateway.settings.receiver,
                to=reply.destination,
                body=reply.body,
                validity_period=reply.validity_seconds,
                content_retention="discard",
            )
            if (
                message.account_sid != self.gateway.settings.account_sid
                or message.from_ != self.gateway.settings.receiver
                or message.to != reply.destination
            ):
                raise ProviderUncertain()
            return self._receipt(message)
        except TwilioRestException as exc:
            # Twilio documents 429 as not processed; all ambiguous errors are terminal
            # uncertain, even for timeouts or server errors.
            if exc.status == 429:
                raise ProviderRateLimited() from None
            if exc.status in (400, 401, 403, 404, 422):
                raise ProviderRejected() from None
            raise ProviderUncertain() from None
        except Exception:  # noqa: BLE001 - provider boundary; ambiguity must not trigger a resend.
            raise ProviderUncertain() from None

    def status(self, sid):
        message = self._fetch(sid)
        if (
            message.from_ != self.gateway.settings.receiver
            or message.direction != "outbound-api"
        ):
            raise ProviderRejected()
        return self._receipt(message)

    def close(self):
        client = self.client.http_client
        if client.session:
            client.session.close()
