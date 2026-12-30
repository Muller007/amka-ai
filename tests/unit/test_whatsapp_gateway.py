from urllib.parse import urlencode

import pytest
from cryptography.exceptions import InvalidTag
from twilio.request_validator import RequestValidator

from amka.application.messaging import (
    WebhookMalformed,
    WebhookRejected,
    WebhookTooLarge,
)
from amka.infrastructure.messaging.payloads import PayloadCipher
from amka.infrastructure.messaging.twilio import (
    MAX_WEBHOOK_BYTES,
    TwilioGateway,
    TwilioSettings,
)

URL = "https://amka.example.test/api/v1/webhooks/whatsapp/twilio"
ACCOUNT = "AC" + "a" * 32
TOKEN = "b" * 32
RECEIVER = "whatsapp:+15550100100"
SENDER = "whatsapp:+15550100101"


@pytest.fixture
def gateway():
    return TwilioGateway(
        TwilioSettings(URL, ACCOUNT, RECEIVER, TOKEN, b"s" * 32, b"p" * 32)
    )


def params(**changes):
    value = {
        "AccountSid": ACCOUNT,
        "To": RECEIVER,
        "From": SENDER,
        "MessageSid": "SM" + "c" * 32,
        "NumMedia": "0",
        "Body": " Synthetic & café + expenses ",
        "ProfileName": "Synthetic",
    }
    value.update(changes)
    return value


def sign(values, url=URL):
    return RequestValidator(TOKEN).compute_signature(url, values)


def test_verified_form_preserves_text_and_hides_numbers(gateway):
    values = params()
    event = gateway.verify_form(urlencode(values).encode(), sign(values))
    assert event.body == values["Body"]
    assert event.provider == "twilio"
    assert len(event.subject_hash) == 64 and SENDER not in event.subject_hash
    assert values["Body"] not in repr(event)
    assert TOKEN not in repr(gateway.settings)


@pytest.mark.parametrize(
    "mutate",
    [
        {"Body": "Tampered"},
        {"ProfileName": "Modified"},
        {"From": "whatsapp:+15550100102"},
    ],
)
def test_change_any_signed_field_fails(gateway, mutate):
    values = params()
    with pytest.raises(WebhookRejected):
        gateway.verify_form(urlencode(values | mutate).encode(), sign(values))


@pytest.mark.parametrize(
    "change",
    [
        {"AccountSid": "AC" + "d" * 32},
        {"To": "whatsapp:+15550100109"},
    ],
)
def test_other_account_or_receiver_rejected_even_if_signed(gateway, change):
    values = params(**change)
    with pytest.raises(WebhookRejected):
        gateway.verify_form(urlencode(values).encode(), sign(values))


def test_wrong_url_duplicate_fields_and_size_rejected(gateway):
    values = params()
    raw = urlencode(values).encode()
    with pytest.raises(WebhookRejected):
        gateway.verify_form(
            raw,
            sign(values, "https://evil.example.test/api/v1/webhooks/whatsapp/twilio"),
        )
    with pytest.raises(WebhookMalformed):
        gateway.verify_form(raw + b"&Body=other", sign(values))
    with pytest.raises(WebhookMalformed):
        gateway.verify_form(raw + b"&Field=%zz", sign(values))
    with pytest.raises(WebhookTooLarge):
        gateway.verify_form(b"x" * (MAX_WEBHOOK_BYTES + 1), sign(values))


@pytest.mark.parametrize(
    "change",
    [
        {"NumMedia": "1", "MediaUrl0": "https://example.test/image"},
        {"Latitude": "1"},
        {"Body": ""},
        {"Body": "x" * 4097},
    ],
)
def test_unsupported_payload_is_never_forwarded(gateway, change):
    values = params(**change)
    result = gateway.verify_form(urlencode(values).encode(), sign(values))
    assert result.body == "" and result.supported_text is False


def test_secrets_distinct_and_https_required():
    with pytest.raises(ValueError):
        TwilioSettings(URL, ACCOUNT, RECEIVER, TOKEN, b"k" * 32, b"k" * 32)
    with pytest.raises(ValueError):
        TwilioSettings(
            URL.replace("https", "http"), ACCOUNT, RECEIVER, TOKEN, b"k" * 32, b"p" * 32
        )
    with pytest.raises(ValueError):
        TwilioSettings(
            URL + "?ignored=1", ACCOUNT, RECEIVER, TOKEN, b"k" * 32, b"p" * 32
        )


def test_envelope_is_authenticated_and_randomized():
    cipher = PayloadCipher(b"z" * 32, "test")
    one = cipher.encrypt("synthetic message", b"scope-1")
    two = cipher.encrypt("synthetic message", b"scope-1")
    assert one != two and b"synthetic message" not in one
    assert cipher.decrypt(one, b"scope-1") == "synthetic message"
    with pytest.raises(InvalidTag):
        cipher.decrypt(one, b"scope-2")
    with pytest.raises(InvalidTag):
        cipher.decrypt(one[:-1] + bytes([one[-1] ^ 1]), b"scope-1")
