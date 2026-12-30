"""Synthetic provider events, signed user tokens, real isolated PostgreSQL."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from twilio.request_validator import RequestValidator

from amka.api.main import create_app
from amka.application.identity import PrivacyPolicy
from amka.infrastructure.auth.tokens import AuthSettings, TokenVerifier
from amka.infrastructure.database.messaging import PostgresMessaging
from amka.infrastructure.database.models import (
    FinancialTransaction,
    InboundMessage,
    InboundPayload,
    MessagingIdentity,
    Proposal,
    WhatsAppLinkChallenge,
)
from amka.infrastructure.database.session import make_sessions
from amka.infrastructure.messaging.payloads import PayloadCipher
from amka.infrastructure.messaging.twilio import (
    MAX_WEBHOOK_BYTES,
    WEBHOOK_PATH,
    TwilioGateway,
    TwilioSettings,
)

pytestmark = pytest.mark.postgres
URL = "https://amka.example.test" + WEBHOOK_PATH
ACCOUNT = "AC" + "a" * 32
TOKEN = "b" * 32
RECEIVER = "whatsapp:+15550100100"
NOTICE = "synthetic-approved-v1"
ACK = {"notice_version": NOTICE, "acknowledged": True}
OPT_IN = {"notice_version": NOTICE, "consented": True}
PHONE = "+15550100101"
ALT_PHONE = "+15550100102"


@pytest.fixture
def env():
    url = os.environ.get("AMKA_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Use an isolated PostgreSQL database.")
    parsed = make_url(url)
    assert parsed.host in ("localhost", "127.0.0.1") and parsed.database.startswith(
        "amka_test_"
    )
    sessions = make_sessions(url)
    # Each test isolates its subject namespace, using synthetic independent keys.
    gateway = TwilioGateway(
        TwilioSettings(URL, ACCOUNT, RECEIVER, TOKEN, os.urandom(32), os.urandom(32))
    )
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    public.update(kid="synthetic", alg="RS256")
    settings = AuthSettings(
        "https://issuer.example.test", "amka-api", "https://issuer.example.test/jwks"
    )
    verifier = TokenVerifier(settings, lambda: [public])
    policy = PrivacyPolicy(
        NOTICE, "https://amka.example.test/privacy/synthetic", True, True
    )
    now = [datetime.now(UTC)]
    service = PostgresMessaging(sessions, policy, gateway, clock=lambda: now[0])
    app = create_app(
        sessions,
        verifier=verifier,
        privacy_policy=policy,
        clock=lambda: now[0],
        twilio_gateway=gateway,
    )
    public_client = TestClient(app)
    users = []

    def client(*, consent=True):
        issued = int(datetime.now(UTC).timestamp())
        token = jwt.encode(
            {
                "iss": settings.issuer,
                "aud": settings.audience,
                "sub": uuid4().hex,
                "sid": uuid4().hex,
                "iat": issued,
                "exp": issued + 600,
            },
            key,
            algorithm="RS256",
            headers={"kid": "synthetic", "typ": "at+jwt"},
        )
        c = TestClient(app, headers={"Authorization": "Bearer " + token})
        result = c.post("/api/v1/onboarding", json=ACK)
        assert result.status_code == 200, result.text
        user_id = result.json()["user_id"]
        users.append(user_id)
        if consent:
            response = c.post("/api/v1/me/consents/whatsapp", json=OPT_IN)
            assert response.status_code == 200, response.text
        result = c.post(
            "/api/v1/businesses",
            json={"display_name": "Synthetic shop", "business_type": "Retail"},
            headers={"Idempotency-Key": str(uuid4())},
        )
        assert result.status_code == 200, result.text
        return c, user_id, result.json()["id"]

    def webhook(
        body, *, phone=PHONE, sid=None, signed=True, fields=None, headers=None, query=""
    ):
        params = {
            "AccountSid": ACCOUNT,
            "To": RECEIVER,
            "From": "whatsapp:" + phone,
            "MessageSid": sid or "SM" + uuid4().hex,
            "NumMedia": "0",
            "Body": body,
        }
        params.update(fields or {})
        signature = (
            RequestValidator(TOKEN).compute_signature(URL, params)
            if signed
            else "invalid"
        )
        return public_client.post(
            WEBHOOK_PATH + query,
            content=urlencode(params),
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Twilio-Signature": signature,
            }
            | (headers or {}),
        ), params["MessageSid"]

    yield sessions, gateway, service, public_client, client, webhook, now
    # Only disposable test payloads, leaving the event tombstones to test immutability.
    if users:
        with sessions.begin() as session:
            session.execute(
                delete(InboundPayload).where(InboundPayload.user_id.in_(users))
            )
    public_client.close()
    sessions.kw["bind"].dispose()


def begin(c, business, phone=PHONE):
    r = c.post(
        "/api/v1/me/whatsapp/challenges", json={"phone": phone, "business_id": business}
    )
    assert r.status_code == 200, r.text
    return r.json()


def channel(c):
    rows = c.get("/api/v1/me/whatsapp/channels").json()
    assert len(rows) == 1
    return rows[0]


def send_link(c, business, webhook, phone=PHONE):
    data = begin(c, business, phone)
    r, _ = webhook(data["command"], phone=phone)
    assert r.status_code == 200, r.text
    status = c.get("/api/v1/me/whatsapp/challenges/" + data["challenge_id"]).json()
    assert status["state"] == "verified", status
    link = channel(c)
    assert status["channel_id"] == link["id"]
    assert data["receiver"] == RECEIVER.removeprefix("whatsapp:")
    return link


def event_state(sessions, sid):
    with sessions.begin() as session:
        row = session.scalar(
            select(InboundMessage).where(InboundMessage.provider_event_id == sid)
        )
        return None if row is None else (row.id, row.state, row.disposition)


def test_disabled_default_and_invalid_requests_are_not_persisted(env):
    sessions, gateway, _svc, pub, _client, webhook, _clock = env
    default = TestClient(create_app(sessions))
    assert default.post(WEBHOOK_PATH).status_code == 503
    assert pub.post(WEBHOOK_PATH).status_code == 403
    r, sid = webhook("forged", signed=False)
    assert r.status_code == 403 and event_state(sessions, sid) is None
    r, sid = webhook("wrong account", fields={"AccountSid": "AC" + "d" * 32})
    assert r.status_code == 403 and event_state(sessions, sid) is None
    r, sid = webhook("no query strings", query="?x=1")
    assert r.status_code == 400 and event_state(sessions, sid) is None
    r = pub.post(
        WEBHOOK_PATH,
        content=b"x" * (MAX_WEBHOOK_BYTES + 1),
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Twilio-Signature": "fake",
        },
    )
    assert r.status_code == 413
    r, sid = webhook(
        "unknown sender",
        headers={"Host": "untrusted.example", "X-Forwarded-Host": "spoof.example"},
    )
    assert r.status_code == 200 and r.text == "<Response/>"
    assert event_state(sessions, sid)[2] == "unlinked"
    r, sid = webhook(
        "attachment",
        fields={"NumMedia": "1", "MediaUrl0": "https://example.test/example"},
    )
    assert r.status_code == 200 and event_state(sessions, sid)[2] == "unsupported"
    assert gateway.settings.auth_token not in r.text


def test_link_requires_consent_membership_correct_phone_and_one_time_proof(env):
    sessions, gateway, _svc, pub, client, webhook, _clock = env
    owner, uid, bid = client(consent=False)
    outsider, _other, other_bid = client()
    assert (
        pub.post(
            "/api/v1/me/whatsapp/challenges", json={"phone": PHONE, "business_id": bid}
        ).status_code
        == 401
    )
    assert (
        owner.post(
            "/api/v1/me/whatsapp/challenges", json={"phone": PHONE, "business_id": bid}
        ).status_code
        == 403
    )
    assert owner.post("/api/v1/me/consents/whatsapp", json=OPT_IN).status_code == 200
    assert (
        owner.post(
            "/api/v1/me/whatsapp/challenges",
            json={"phone": PHONE, "business_id": other_bid},
        ).status_code
        == 404
    )
    challenge = begin(owner, bid)
    command = challenge["command"]
    status_path = "/api/v1/me/whatsapp/challenges/" + challenge["challenge_id"]
    assert outsider.get(status_path).status_code == 404
    assert (
        owner.post(
            "/api/v1/me/whatsapp/challenges", json={"phone": PHONE, "business_id": bid}
        ).status_code
        == 429
    )
    r, sid = webhook(command, phone=ALT_PHONE)
    assert r.status_code == 200 and event_state(sessions, sid)[2] == "link_rejected"
    assert owner.get(status_path).json()["state"] == "pending"
    r, sid = webhook(command)
    assert r.status_code == 200 and event_state(sessions, sid)[2] == "link_verified"
    assert owner.get(status_path).json()["state"] == "verified"
    link = channel(owner)
    assert link["active"] and link["business_id"] == bid and PHONE not in str(link)
    assert outsider.get("/api/v1/me/whatsapp/channels").json() == []
    assert (
        outsider.post(f"/api/v1/me/whatsapp/channels/{link['id']}/unlink").status_code
        == 404
    )
    # The same proof cannot be replayed using a new provider event ID.
    _, new_sid = webhook(command)
    assert event_state(sessions, new_sid)[2] == "link_rejected"
    # An independently authenticated account can't take over an existing verified number.
    bad = begin(outsider, other_bid)
    _, bad_sid = webhook(bad["command"])
    assert event_state(sessions, bad_sid)[2] == "link_rejected"
    assert outsider.get("/api/v1/me/whatsapp/channels").json() == []
    with sessions.begin() as session:
        row = session.get(WhatsAppLinkChallenge, challenge["challenge_id"])
        assert row.code_hash != command.split()[
            1
        ] and row.subject_hash == gateway.subject_hash(PHONE)
        link_row = session.get(MessagingIdentity, link["id"])
        assert str(link_row.user_id) == uid and link_row.provider_subject_hash != PHONE


def test_expired_and_logged_out_challenges_cannot_link(env):
    sessions, _gateway, _svc, _pub, client, webhook, clock = env
    owner, _uid, bid = client()
    challenge = begin(owner, bid)
    clock[0] += timedelta(minutes=11)
    _, sid = webhook(challenge["command"])
    assert event_state(sessions, sid)[2] == "link_rejected"
    assert (
        owner.get("/api/v1/me/whatsapp/challenges/" + challenge["challenge_id"]).json()[
            "state"
        ]
        == "expired"
    )
    fresh = begin(owner, bid)
    assert owner.post("/api/v1/me/logout").status_code == 200
    _, sid = webhook(fresh["command"])
    assert event_state(sessions, sid)[2] == "link_rejected"


def test_concurrent_duplicate_is_durable_encrypted_and_not_a_transaction(env):
    sessions, _gateway, service, _pub, client, webhook, _clock = env
    owner, uid, bid = client()
    send_link(owner, bid, webhook)
    body, sid = "Synthetic sale R150.25", "SM" + uuid4().hex
    with ThreadPoolExecutor(max_workers=5) as executor:
        results = list(executor.map(lambda _: webhook(body, sid=sid)[0], range(5)))
    assert all(r.status_code == 200 and r.text == "<Response/>" for r in results)
    event_id, state, disposition = event_state(sessions, sid)
    assert (state, disposition) == ("received", "queued")
    with sessions.begin() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(InboundMessage)
                .where(InboundMessage.provider_event_id == sid)
            )
            == 1
        )
        row = session.get(InboundPayload, event_id)
        assert body.encode() not in row.ciphertext and str(row.business_id) == bid
        assert (
            session.scalar(
                select(func.count())
                .select_from(Proposal)
                .where(Proposal.business_id == bid)
            )
            == 0
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(FinancialTransaction)
                .where(FinancialTransaction.business_id == bid)
            )
            == 0
        )
    work = service.claim()
    assert (
        str(work.user_id) == uid and str(work.business_id) == bid and work.body == body
    )
    assert service.claim() is None
    assert service.finish(work.message_id, work.lease_id)
    assert not service.finish(work.message_id, work.lease_id)
    assert webhook(body, sid=sid)[0].status_code == 200
    assert service.claim() is None
    assert event_state(sessions, sid)[1:] == ("processed", "handled")
    with pytest.raises(IntegrityError), sessions.begin() as session:
        session.execute(
            text("DELETE FROM amka_inbound_messages WHERE id=:id"), {"id": event_id}
        )


def test_revoked_consent_and_link_generation_stop_queued_and_future_work(env):
    sessions, _gateway, service, _pub, client, webhook, clock = env
    owner, _uid, bid = client()
    link = send_link(owner, bid, webhook)
    _, sid = webhook("Stale message")
    optional = next(
        r
        for r in owner.get("/api/v1/me/consents").json()
        if r["purpose"] == "whatsapp_contact"
    )
    assert (
        owner.post(f"/api/v1/me/consents/{optional['id']}/withdraw").status_code == 200
    )
    assert not channel(owner)["active"]
    assert owner.get("/api/v1/businesses").status_code == 200
    assert service.claim() is None
    assert event_state(sessions, sid)[2] == "not_authorized"
    assert owner.post("/api/v1/me/consents/whatsapp", json=OPT_IN).status_code == 200
    _, sid = webhook("Re-consent alone cannot reactivate link")
    assert event_state(sessions, sid)[2] == "not_authorized"
    clock[0] += timedelta(seconds=31)
    assert send_link(owner, bid, webhook)["id"] == link["id"]
    _, sid = webhook("Queued before unlink")
    assert (
        owner.post(f"/api/v1/me/whatsapp/channels/{link['id']}/unlink").status_code
        == 200
    )
    assert service.claim() is None
    assert event_state(sessions, sid)[2] == "not_authorized"
    _, sid = webhook("After unlink")
    assert event_state(sessions, sid)[2] == "not_authorized"


def test_context_switch_and_retry_crash_recovery(env):
    sessions, _gateway, service, _pub, client, webhook, clock = env
    owner, _uid, bid = client()
    _outsider, _other, outside_bid = client()
    link = send_link(owner, bid, webhook)
    path = f"/api/v1/me/whatsapp/channels/{link['id']}/business"
    assert owner.put(path, json={"business_id": outside_bid}).status_code == 404
    second = owner.post(
        "/api/v1/businesses",
        json={"display_name": "Other shop", "business_type": "Retail"},
        headers={"Idempotency-Key": str(uuid4())},
    ).json()["id"]
    _, old = webhook("Old business")
    assert owner.put(path, json={"business_id": second}).status_code == 200
    assert service.claim() is None
    assert event_state(sessions, old)[2] == "not_authorized"
    _, sid = webhook("Retry me")
    first = service.claim()
    assert str(first.business_id) == second
    # Simulate worker crash; lease expires and is reclaimed, never finished by the old worker.
    clock[0] += timedelta(seconds=61)
    second_lease = service.claim()
    assert second_lease.attempt == 2 and second_lease.lease_id != first.lease_id
    assert not service.finish(first.message_id, first.lease_id)
    assert service.finish(second_lease.message_id, second_lease.lease_id, retry=True)
    assert service.claim() is None
    clock[0] += timedelta(seconds=61)
    third = service.claim()
    assert third.attempt == 3
    assert service.finish(third.message_id, third.lease_id, retry=True)
    assert event_state(sessions, sid)[1:] == ("failed", "retry_exhausted")
    assert service.claim() is None


def test_failed_acceptance_rolls_back_provider_marker_and_retry_is_safe(
    env, monkeypatch
):
    sessions, _gateway, service, _pub, client, webhook, _clock = env
    owner, _uid, bid = client()
    send_link(owner, bid, webhook)
    sid = "SM" + uuid4().hex

    def fail(*args, **kwargs):
        raise SQLAlchemyError("synthetic storage failure")

    with monkeypatch.context() as patch:
        patch.setattr(PayloadCipher, "encrypt", fail)
        response, _ = webhook("Retry after failure", sid=sid)
        assert response.status_code == 503
    assert event_state(sessions, sid) is None
    assert webhook("Retry after failure", sid=sid)[0].status_code == 200
    work = service.claim()
    assert work.body == "Retry after failure"
    assert service.finish(work.message_id, work.lease_id)


def test_expired_payload_purged_without_decryption_key(env):
    sessions, _gateway, service, _pub, client, webhook, clock = env
    owner, _uid, bid = client()
    send_link(owner, bid, webhook)
    _, sid = webhook("Do not retain indefinitely")
    event_id = event_state(sessions, sid)[0]
    clock[0] += timedelta(hours=25)
    assert service.claim() is None
    maintenance = PostgresMessaging(sessions, None, clock=lambda: clock[0])
    assert maintenance.purge_expired() >= 1
    assert event_state(sessions, sid)[2] == "expired"
    with sessions.begin() as session:
        assert session.get(InboundPayload, event_id) is None


def test_membership_removal_and_reinvite_do_not_reactivate_old_link(env):
    sessions, _gateway, service, _pub, client, webhook, clock = env
    owner, _owner_uid, bid = client()
    member, member_uid, _other = client()
    path = f"/api/v1/businesses/{bid}"

    def invite():
        r = owner.post(
            path + "/invitations", json={"recipient_id": member_uid, "role": "editor"}
        )
        assert r.status_code == 200, r.text
        assert (
            member.post(
                "/api/v1/invitations/redeem", json={"token": r.json()["token"]}
            ).status_code
            == 200
        )

    invite()
    link = send_link(member, bid, webhook)
    _, sid = webhook("Queued before removal")
    assert owner.post(path + f"/members/{member_uid}/disable").status_code == 200
    assert not channel(member)["active"]
    invite()
    # Reinstatement does not resurrect historical authorization.
    assert not channel(member)["active"]
    assert service.claim() is None
    assert event_state(sessions, sid)[2] == "not_authorized"
    clock[0] += timedelta(seconds=31)
    assert send_link(member, bid, webhook)["id"] == link["id"]
    assert (
        owner.put(
            path + f"/members/{member_uid}/role", json={"role": "viewer"}
        ).status_code
        == 200
    )
    assert not channel(member)["active"]
    _, sid = webhook("Old role cannot route a message")
    assert event_state(sessions, sid)[2] == "not_authorized"


def test_two_simultaneous_link_proofs_cannot_claim_same_number(env):
    sessions, _gateway, _svc, _pub, client, webhook, _clock = env
    first, _uid, bid = client()
    second, _other, bid2 = client()
    codes = [begin(first, bid)["command"], begin(second, bid2)["command"]]
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda code: webhook(code), codes))
    assert all(r.status_code == 200 for r, _ in replies)
    results = [event_state(sessions, sid)[2] for _, sid in replies]
    assert sorted(results) == ["link_rejected", "link_verified"]
    assert sorted(
        len(c.get("/api/v1/me/whatsapp/channels").json()) for c in (first, second)
    ) == [0, 1]


def test_backpressure_does_not_ack_or_persist_unaccepted_message(env, monkeypatch):
    sessions, _gateway, service, _pub, client, webhook, _clock = env
    owner, _uid, bid = client()
    send_link(owner, bid, webhook)
    monkeypatch.setattr(
        "amka.infrastructure.database.messaging.MAX_PENDING_PER_USER", 1
    )
    assert webhook("first")[0].status_code == 200
    r, sid = webhook("second")
    assert r.status_code == 503 and event_state(sessions, sid) is None
    work = service.claim()
    assert service.finish(work.message_id, work.lease_id)
    assert webhook("second", sid=sid)[0].status_code == 200
    work = service.claim()
    assert work.body == "second" and service.finish(work.message_id, work.lease_id)
