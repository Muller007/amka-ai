"""Provider contract tested with fake SDK only; no credentials or external requests."""

from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest
from twilio.base.exceptions import TwilioRestException

from amka.application.outbound import ProviderRateLimited, ProviderUncertain, Reply
from amka.application.reporting import calendar_period, report_command
from amka.infrastructure.messaging.twilio_outbound import (
    TwilioOutbound,
    outbound_enabled,
)


def test_calendar_periods_and_explicit_command_only():
    day = date(2026, 12, 30)
    assert calendar_period("week", day) == (date(2026, 12, 28), date(2026, 12, 31))
    assert calendar_period("month", day) == (date(2026, 12, 1), date(2026, 12, 31))
    assert calendar_period("yesterday", date(2027, 1, 1)) == (
        date(2026, 12, 31),
        date(2027, 1, 1),
    )
    assert report_command("summary TODAY", day) == (day, date(2026, 12, 31))
    assert report_command("summary today send to another number", day) is None


def test_outbound_disabled_by_default(monkeypatch):
    monkeypatch.delenv("AMKA_ENABLE_WHATSAPP_OUTBOUND", raising=False)
    assert not outbound_enabled()
    assert TwilioOutbound.from_environment(None) is None
    monkeypatch.setenv("AMKA_ENABLE_WHATSAPP_OUTBOUND", "typo")
    with pytest.raises(ValueError):
        outbound_enabled()


def test_twilio_provider_contract_and_error_classification():
    account = "AC" + "a" * 32
    sid = "SM" + "a" * 32
    from_addr, to_addr = "whatsapp:+15550100100", "whatsapp:+15550100101"
    record = SimpleNamespace(
        sid=sid,
        account_sid=account,
        from_=from_addr,
        to=to_addr,
        date_created=datetime.now(UTC),
        direction="outbound-api",
        status="queued",
    )
    gateway = SimpleNamespace(
        settings=SimpleNamespace(account_sid=account, receiver=from_addr)
    )

    class Messages:
        error = None
        args = None

        def __call__(self, value):
            assert value == sid
            return self

        def fetch(self):
            return record

        def create(self, **kwargs):
            self.args = kwargs
            if self.error:
                raise self.error
            return record

    messages = Messages()
    provider = TwilioOutbound(gateway, SimpleNamespace(messages=messages))
    reply = Reply(to_addr, "Synthetic reply", 60)
    accepted = provider.send(reply)
    assert accepted.sid == sid and accepted.state == "accepted"
    assert messages.args == {
        "from_": from_addr,
        "to": to_addr,
        "body": "Synthetic reply",
        "validity_period": 60,
        "content_retention": "discard",
    }
    record.status = "delivered"
    assert provider.status(sid).state == "delivered"
    assert (
        provider.origin(sid).direction == "outbound-api"
    )  # persistence layer rejects this as an inbound origin
    messages.error = TwilioRestException(429, "/synthetic", msg="do not log")
    with pytest.raises(ProviderRateLimited):
        provider.send(reply)
    messages.error = TwilioRestException(503, "/synthetic", msg="do not log")
    with pytest.raises(ProviderUncertain):
        provider.send(reply)
    messages.error = TimeoutError("do not log")
    with pytest.raises(ProviderUncertain):
        provider.send(reply)
