"""End-to-end signed synthetic tokens and real isolated PostgreSQL."""

import csv
import io
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

from amka.api.main import create_app
from amka.application.identity import PrivacyPolicy
from amka.infrastructure.auth.tokens import AuthSettings, TokenVerifier
from amka.infrastructure.database.exports import ExportSettings, PostgresExports
from amka.infrastructure.database.models import (
    AuthIdentity,
    AuthSession,
    BusinessInvitation,
    ReportExport,
)
from amka.infrastructure.database.session import make_sessions

pytestmark = pytest.mark.postgres
ACK = {"notice_version": "pilot-1", "acknowledged": True}
BUSINESS = {"display_name": "Synthetic shop", "business_type": "Retail"}


@pytest.fixture
def env():
    url = os.environ.get("AMKA_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Use an isolated PostgreSQL test DB.")
    parsed = make_url(url)
    assert parsed.host in ("localhost", "127.0.0.1") and parsed.database.startswith(
        "amka_test_"
    )
    sessions = make_sessions(url)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    public.update(kid="synthetic", alg="RS256")
    settings = AuthSettings(
        "https://issuer.example.test", "amka-api", "https://issuer.example.test/jwks"
    )
    verifier = TokenVerifier(settings, lambda: [public])
    policy = PrivacyPolicy("pilot-1", "https://amka.example.test/privacy/pilot-1", True)
    current = [datetime.now(UTC)]

    def app(version="pilot-1", enabled=True, whatsapp=False, exports=None):
        return create_app(
            sessions,
            verifier=verifier,
            privacy_policy=PrivacyPolicy(version, policy.notice_url, enabled, whatsapp),
            clock=lambda: current[0],
            export_settings=exports,
        )

    def token(subject, sid=None, **claims):
        now = int(datetime.now(UTC).timestamp())
        return jwt.encode(
            {
                "iss": settings.issuer,
                "aud": settings.audience,
                "sub": subject,
                "sid": sid or uuid4().hex,
                "iat": now,
                "exp": now + 600,
                "email": "same@example.test",
            }
            | claims,
            key,
            algorithm="RS256",
            headers={"kid": "synthetic", "typ": "at+jwt"},
        )

    application = app()

    def client(subject=None, sid=None, application=application):
        return TestClient(
            application,
            headers={"Authorization": "Bearer " + token(subject or uuid4().hex, sid)},
        )

    yield sessions, client, app, current
    sessions.kw["bind"].dispose()


def enroll(c):
    r = c.post("/api/v1/onboarding", json=ACK)
    assert r.status_code == 200, r.text
    return r.json()["user_id"]


def business(c, key=None, body=BUSINESS):
    return c.post(
        "/api/v1/businesses",
        json=body,
        headers={"Idempotency-Key": str(key or uuid4())},
    )


def test_enrollment_requires_current_notice_is_idempotent_and_never_links_email(env):
    sessions, client, app, _clock = env
    subject = uuid4().hex
    c = client(subject)
    assert c.get("/api/v1/me").status_code == 403
    assert (
        c.post("/api/v1/onboarding", json=ACK | {"acknowledged": False}).status_code
        == 422
    )
    assert (
        c.post("/api/v1/onboarding", json=ACK | {"notice_version": "old"}).status_code
        == 409
    )
    assert (
        client(subject, application=app(enabled=False))
        .post("/api/v1/onboarding", json=ACK)
        .status_code
        == 403
    )
    with sessions.begin() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(AuthIdentity)
                .where(AuthIdentity.subject == subject)
            )
            == 0
        )
    with ThreadPoolExecutor(max_workers=3) as pool:
        ids = list(pool.map(lambda _: enroll(c), range(3)))
    assert len(set(ids)) == 1
    assert enroll(client(subject)) == ids[0]
    assert enroll(client()) != ids[0]  # identical email claim cannot link accounts
    assert c.get("/api/v1/me").json()["id"] == ids[0]
    assert len(c.get("/api/v1/me/consents").json()) == 1


def test_notice_version_withdraw_reaccept_history_and_own_scope(env):
    sessions, client, app, _clock = env
    subject = uuid4().hex
    c = client(subject)
    user_id = enroll(c)
    other = client()
    enroll(other)
    original = c.get("/api/v1/me/consents").json()[0]
    assert (
        other.post(f"/api/v1/me/consents/{original['id']}/withdraw").status_code == 404
    )
    r = c.post(f"/api/v1/me/consents/{original['id']}/withdraw")
    assert r.status_code == 200 and r.json()["withdrawn_at"]
    assert c.get("/api/v1/businesses").status_code == 403
    assert c.get("/api/v1/me/consents").status_code == 200
    new = c.post("/api/v1/me/consents", json=ACK).json()
    assert new["id"] != original["id"]
    assert len(c.get("/api/v1/me/consents").json()) == 2
    revised = client(subject, application=app(version="pilot-2"))
    assert revised.get("/api/v1/businesses").status_code == 403
    assert revised.post("/api/v1/me/consents", json=ACK).status_code == 409
    assert (
        revised.post(
            "/api/v1/me/consents", json=ACK | {"notice_version": "pilot-2"}
        ).status_code
        == 200
    )
    assert revised.get("/api/v1/me").json()["id"] == user_id
    with pytest.raises(IntegrityError), sessions.begin() as session:
        session.execute(
            text("UPDATE amka_consent_records SET notice_version='fake' WHERE id=:id"),
            {"id": original["id"]},
        )
    with pytest.raises(IntegrityError), sessions.begin() as session:
        session.execute(
            text("DELETE FROM amka_identity_audit_events WHERE user_id=:id"),
            {"id": user_id},
        )


def test_logout_rejects_refreshed_same_session_and_timeout(env):
    sessions, client, _app, clock = env
    subject, sid = uuid4().hex, uuid4().hex
    c = client(subject, sid)
    enroll(c)
    assert c.post("/api/v1/me/logout").json()["status"] == "revoked"
    assert c.get("/api/v1/me").status_code == 401
    assert client(subject, sid).get("/api/v1/me").status_code == 401
    fresh = client(subject)
    assert fresh.get("/api/v1/me").status_code == 200
    clock[0] += timedelta(minutes=31)
    assert fresh.get("/api/v1/me").status_code == 401
    with sessions.begin() as session:
        identity = session.scalar(
            select(AuthIdentity).where(AuthIdentity.subject == subject)
        )
        rows = session.scalars(
            select(AuthSession).where(AuthSession.identity_id == identity.id)
        ).all()
        assert all(
            len(row.session_hash) == 64 and row.session_hash != sid for row in rows
        )
        assert len(rows) == 2


def test_business_invitation_is_owner_only_recipient_bound_and_single_use(env):
    sessions, client, _app, _clock = env
    owner, recipient, outsider = client(), client(), client()
    owner_id, recipient_id, outsider_id = map(enroll, (owner, recipient, outsider))
    key = uuid4()
    r = business(owner, key)
    assert r.status_code == 200, r.text
    bid = r.json()["id"]
    assert business(owner, key).json()["id"] == bid
    assert (
        business(owner, key, BUSINESS | {"display_name": "Changed"}).status_code == 409
    )
    path = f"/api/v1/businesses/{bid}"
    assert outsider.get(path + "/members").status_code == 404
    assert (
        owner.post(
            path + "/invitations", json={"recipient_id": recipient_id, "role": "owner"}
        ).status_code
        == 422
    )
    invite = owner.post(
        path + "/invitations", json={"recipient_id": recipient_id, "role": "viewer"}
    )
    assert invite.status_code == 200, invite.text
    data = invite.json()
    assert (
        outsider.post(
            "/api/v1/invitations/redeem", json={"token": data["token"]}
        ).status_code
        == 404
    )
    joined = recipient.post("/api/v1/invitations/redeem", json={"token": data["token"]})
    assert joined.status_code == 200, joined.text
    assert joined.json()["role"] == "viewer"
    assert (
        recipient.post(
            "/api/v1/invitations/redeem", json={"token": data["token"]}
        ).status_code
        == 404
    )
    assert (
        recipient.post(
            path + "/invitations", json={"recipient_id": outsider_id, "role": "editor"}
        ).status_code
        == 403
    )
    assert owner.post(path + f"/members/{owner_id}/disable").status_code == 403
    # Verify the existing ledger endpoints enforce real signed-token membership, not only listings.
    payload = {
        "direction": "income",
        "amount": "15.25",
        "currency": "ZAR",
        "occurred_at": "2026-12-29T12:00:00+02:00",
        "description": "Synthetic sale",
    }

    def propose(c):
        return c.post(
            path + "/proposals", json=payload, headers={"Idempotency-Key": str(uuid4())}
        )

    assert propose(outsider).status_code == 404
    assert propose(recipient).status_code == 403
    assert (
        owner.put(
            path + f"/members/{recipient_id}/role", json={"role": "editor"}
        ).status_code
        == 200
    )
    assert propose(recipient).status_code == 200
    assert (
        owner.put(
            path + f"/members/{owner_id}/role", json={"role": "viewer"}
        ).status_code
        == 403
    )
    assert owner.post(path + f"/members/{recipient_id}/disable").status_code == 200
    assert propose(recipient).status_code == 404
    assert recipient.get("/api/v1/businesses").json() == []
    with sessions.begin() as session:
        item = session.get(BusinessInvitation, data["id"])
        assert item.token_hash != data["token"] and len(item.token_hash) == 64


def test_whatsapp_contact_opt_in_separate_optional_and_withdrawable(env):
    _sessions, client, app, _clock = env
    subject = uuid4().hex
    c = client(subject)
    enroll(c)
    path = "/api/v1/me/consents/whatsapp"
    body = {"notice_version": "pilot-1", "consented": True}
    assert c.post(path, json=body).status_code == 403
    assert c.get("/api/v1/businesses").status_code == 200
    enabled = client(subject, application=app(whatsapp=True))
    assert enabled.post(path, json=body | {"consented": 1}).status_code == 422
    assert enabled.post(path, json=body | {"notice_version": "old"}).status_code == 409
    r = enabled.post(path, json=body)
    assert r.status_code == 200, r.text
    consent = r.json()
    assert consent["purpose"] == "whatsapp_contact"
    assert enabled.post(path, json=body).json()["id"] == consent["id"]
    assert (
        enabled.post(f"/api/v1/me/consents/{consent['id']}/withdraw").status_code == 200
    )
    assert enabled.get("/api/v1/businesses").status_code == 200
    assert len(enabled.get("/api/v1/me/consents").json()) == 2


def test_private_exports_signed_owner_and_worker(env):
    sessions, client, app, clock = env
    key = ExportSettings(os.urandom(32))
    subject = uuid4().hex
    configured = app(exports=key)
    owner = client(subject, application=configured)
    outsider, viewer = client(application=configured), client(application=configured)
    owner_id, _, viewer_id = map(enroll, (owner, outsider, viewer))
    bid = business(owner).json()["id"]
    root = f"/api/v1/businesses/{bid}"
    path = root + "/exports"
    assert client(subject).get(path).status_code == 503
    assert TestClient(configured).get(path).status_code == 401
    assert outsider.get(path).status_code == 404
    invitation = owner.post(
        root + "/invitations", json={"recipient_id": viewer_id, "role": "viewer"}
    ).json()
    assert (
        viewer.post(
            "/api/v1/invitations/redeem", json={"token": invitation["token"]}
        ).status_code
        == 200
    )
    assert viewer.get(path).status_code == 403
    today = clock[0].date()
    start = today - timedelta(days=3)
    period = {"start": start.isoformat(), "end": today.isoformat()}
    payload = {
        "direction": "income",
        "amount": "0.1234",
        "currency": "ZAR",
        "occurred_at": f"{start.isoformat()}T12:00:00+02:00",
        "description": "=1+2 synthetic export",
    }
    proposal = owner.post(
        root + "/proposals", json=payload, headers={"Idempotency-Key": str(uuid4())}
    )
    assert proposal.status_code == 200, proposal.text
    assert (
        owner.post(f"/api/v1/proposals/{proposal.json()['id']}/confirm").status_code
        == 200
    )
    # Pending proposals must not enter the output.
    assert (
        owner.post(
            root + "/proposals",
            json=payload | {"amount": "99.0000"},
            headers={"Idempotency-Key": str(uuid4())},
        ).status_code
        == 200
    )

    def create(body=period, request_key=None):
        return owner.post(
            path, json=body, headers={"Idempotency-Key": str(request_key or uuid4())}
        )

    request_key = uuid4()
    with ThreadPoolExecutor(max_workers=3) as pool:
        replies = list(pool.map(lambda _: create(request_key=request_key), range(3)))
    assert all(r.status_code == 202 for r in replies), [r.text for r in replies]
    job = replies[0].json()
    assert all(r.json()["id"] == job["id"] for r in replies)
    assert (
        create(
            period | {"start": (start - timedelta(days=1)).isoformat()}, request_key
        ).status_code
        == 409
    )
    assert create(period | {"start": "1900-01-01"}).status_code == 422
    target = path + "/" + job["id"]
    assert owner.post(target + "/download").status_code == 409
    assert outsider.post(target + "/download").status_code == 404
    assert viewer.post(target + "/download").status_code == 404
    store = PostgresExports(
        sessions,
        PrivacyPolicy("pilot-1", "https://amka.example.test/privacy/pilot-1", True),
        key,
        clock=lambda: clock[0],
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: store.run_once(), range(2)))
    assert sorted(outcomes) == ["idle", "ready"]
    assert owner.get(target).json()["state"] == "ready"
    response = owner.post(target + "/download")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["cache-control"] == "no-store"
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert len(rows) == 2
    assert rows[0]["recorded_income"] == "0.1234"
    assert rows[0]["confirmed_count"] == "1"
    assert rows[1]["amount"] == "0.1234"
    assert rows[1]["description_text"] == "'=1+2 synthetic export"
    assert "payload" not in owner.get(path).json()[0]
    with sessions.begin() as session:
        stored = session.scalar(
            select(ReportExport).where(ReportExport.id == UUID(job["id"]))
        )
        assert (
            stored.payload != response.content
            and b"synthetic export" not in stored.payload
        )
    wrong_key = client(subject, application=app(exports=ExportSettings(os.urandom(32))))
    assert wrong_key.post(target + "/download").status_code == 503
    # Access changes invalidate old job grants even after re-acknowledgement.
    original = owner.get("/api/v1/me/consents").json()[0]
    assert (
        owner.post(f"/api/v1/me/consents/{original['id']}/withdraw").status_code == 200
    )
    assert owner.post(target + "/download").status_code == 403
    assert owner.post("/api/v1/me/consents", json=ACK).status_code == 200
    assert owner.get(target).status_code == 404
    assert owner.get(path).json() == []
    # New requests are separately bounded and cancellable.
    pending = [create().json() for _ in range(3)]
    assert create().status_code == 429
    first = path + "/" + pending[0]["id"]
    assert owner.post(first + "/cancel").json()["state"] == "cancelled"
    assert owner.post(first + "/download").status_code == 409
    assert store.run_once() == "ready"
    ready = path + "/" + pending[1]["id"]
    clock[0] += timedelta(hours=2)
    fresh = client(subject, application=configured)
    assert fresh.post(ready + "/download").status_code == 409
    assert fresh.get(ready).json()["state"] == "expired"
    assert store.purge()["expired"] >= 2
    with sessions.begin() as session:
        assert all(
            row.payload is None
            for row in session.scalars(
                select(ReportExport).where(ReportExport.requester_id == UUID(owner_id))
            ).all()
        )
    clock[0] += timedelta(days=8)
    assert store.purge()["metadata_purged"] >= 4
