"""Run only against an explicitly named, isolated loopback PostgreSQL test database."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

from amka.api.main import create_app
from amka.infrastructure.database.models import (
    AuditEvent,
    Business,
    FinancialTransaction,
    InboundMessage,
    Membership,
    OutboxEvent,
    Proposal,
    User,
)
from amka.infrastructure.database.session import make_sessions

pytestmark = pytest.mark.postgres
PERIOD = "?start=2026-12-29&end=2026-12-30"
CLOCK = lambda: datetime(2026, 12, 30, 12, tzinfo=UTC)
PAYLOAD = {
    "direction": "income",
    "amount": "150.0000",
    "currency": "ZAR",
    "occurred_at": "2026-12-29T12:00:00+02:00",
    "description": "Synthetic sale",
}


@pytest.fixture
def env():
    url = os.environ.get("AMKA_TEST_DATABASE_URL")
    if not url:
        pytest.skip("AMKA_TEST_DATABASE_URL is unset; use isolated PostgreSQL.")
    parsed = make_url(url)
    assert parsed.host in ("localhost", "127.0.0.1") and parsed.database.startswith(
        "amka_test_"
    ), "Tests refuse non-isolated databases"
    sessions = make_sessions(url)
    ids = {
        name: uuid4()
        for name in (
            "owner",
            "other",
            "viewer",
            "disabled",
            "business",
            "other_business",
        )
    }
    with sessions.begin() as session:
        session.add_all(
            [User(id=ids[name]) for name in ("owner", "other", "viewer", "disabled")]
        )
        session.add_all(
            [
                Business(
                    id=ids[name], display_name="Synthetic shop", business_type="Retail"
                )
                for name in ("business", "other_business")
            ]
        )
        session.flush()
        session.add_all(
            [
                Membership(
                    business_id=ids["business"], user_id=ids["owner"], role="owner"
                ),
                Membership(
                    business_id=ids["business"], user_id=ids["viewer"], role="viewer"
                ),
                Membership(
                    business_id=ids["business"],
                    user_id=ids["disabled"],
                    role="editor",
                    status="disabled",
                ),
                Membership(
                    business_id=ids["other_business"],
                    user_id=ids["other"],
                    role="owner",
                ),
            ]
        )
    # Test-only identity adapter; no application route or environment can enable it.
    tokens = {
        uuid4().hex: ids[name] for name in ("owner", "other", "viewer", "disabled")
    }
    roles = {
        name: token
        for name, token in zip(("owner", "other", "viewer", "disabled"), tokens)
    }

    def resolve(request):
        return tokens.get(
            request.headers.get("Authorization", "").removeprefix("Bearer ")
        )

    app = create_app(sessions, resolve, clock=CLOCK)
    clients = {
        name: TestClient(app, headers={"Authorization": "Bearer " + token})
        for name, token in roles.items()
    }
    yield sessions, ids, clients, app
    for client in clients.values():
        client.close()
    sessions.kw["bind"].dispose()


def paths(ids):
    return f"/api/v1/businesses/{ids['business']}"


def propose(c, ids, payload=PAYLOAD, key=None):
    return c.post(
        paths(ids) + "/proposals",
        json=payload,
        headers={"Idempotency-Key": str(key or uuid4())},
    )


def confirmation(c, proposal):
    return c.post(f"/api/v1/proposals/{proposal}/confirm")


def summary(c, ids):
    return c.get(paths(ids) + "/summary" + PERIOD)


def test_confirmation_replay_reconciliation_and_atomic_outbox(env):
    sessions, ids, clients, _app = env
    c = clients["owner"]
    assert c.get("/ready").status_code == 200
    initial = summary(c, ids).json()
    assert initial["has_records"] is False and initial["net_recorded_movement"] is None
    key = uuid4()
    r = propose(c, ids, key=key)
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    assert propose(c, ids, key=key).json()["id"] == pid
    assert propose(c, ids, PAYLOAD | {"amount": "151"}, key).status_code == 409
    assert summary(c, ids).json()["confirmed_count"] == 0
    # Simultaneous confirmation retries must resolve to the same committed row.
    with ThreadPoolExecutor(max_workers=3) as pool:
        replies = list(pool.map(lambda _: confirmation(c, pid), range(3)))
    assert all(r.status_code == 200 for r in replies), [r.text for r in replies]
    assert len({r.json()["id"] for r in replies}) == 1
    expense = propose(
        c, ids, PAYLOAD | {"direction": "expense", "amount": "40"}
    ).json()["id"]
    assert confirmation(c, expense).status_code == 200
    s = summary(c, ids).json()
    assert (
        s["recorded_income"],
        s["recorded_expenses"],
        s["net_recorded_movement"],
        s["confirmed_count"],
    ) == ("150.0000", "40.0000", "110.0000", 2)
    with sessions.begin() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(FinancialTransaction)
                .where(FinancialTransaction.business_id == ids["business"])
            )
            == 2
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(OutboxEvent.business_id == ids["business"])
            )
            == 2
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(
                    AuditEvent.business_id == ids["business"],
                    AuditEvent.action == "transaction.confirmed",
                )
            )
            == 2
        )
    # Fresh API process adapter sees the same persisted data.
    recreated = create_app(sessions, lambda request: ids["owner"], clock=CLOCK)
    with TestClient(recreated) as fresh:
        assert summary(fresh, ids).json()["net_recorded_movement"] == "110.0000"


def test_cross_tenant_isolation_and_roles(env):
    _, ids, clients, app = env
    owner, other, viewer, disabled = (
        clients[x] for x in ("owner", "other", "viewer", "disabled")
    )
    assert other.get(paths(ids) + "/summary" + PERIOD).status_code == 404
    assert disabled.get(paths(ids) + "/summary" + PERIOD).status_code == 404
    assert viewer.get(paths(ids) + "/summary" + PERIOD).status_code == 200
    assert propose(viewer, ids).status_code == 403
    pid = propose(owner, ids).json()["id"]
    assert confirmation(other, pid).status_code == 404
    assert confirmation(viewer, pid).status_code == 403
    tx = confirmation(owner, pid).json()["id"]
    assert other.get(f"/api/v1/transactions/{tx}/adjustments").status_code == 404
    assert (
        other.post(
            f"/api/v1/transactions/{tx}/adjustments",
            json={"kind": "void", "reason": "test"},
            headers={"Idempotency-Key": str(uuid4())},
        ).status_code
        == 404
    )
    assert other.get(paths(ids) + "/transactions" + PERIOD).status_code == 404
    with TestClient(app) as anonymous:
        assert (
            anonymous.get(
                paths(ids) + "/summary" + PERIOD,
                headers={"X-User-ID": str(ids["owner"])},
            ).status_code
            == 401
        )
    assert len(other.get("/api/v1/businesses").json()) == 1


def test_correction_void_audit_and_immutable_history(env):
    sessions, ids, clients, _ = env
    c = clients["owner"]
    pid = propose(c, ids).json()["id"]
    tx_id = confirmation(c, pid).json()["id"]
    url = f"/api/v1/transactions/{tx_id}/adjustments"
    correction = {
        "kind": "correct",
        "reason": "Synthetic correction",
        "replacement": PAYLOAD | {"amount": "120.0000"},
    }
    key = {"Idempotency-Key": str(uuid4())}
    a = c.post(url, json=correction, headers=key)
    assert a.status_code == 200, a.text
    assert c.post(url, json=correction, headers=key).json()["id"] == a.json()["id"]
    assert summary(c, ids).json()["net_recorded_movement"] == "120.0000"
    assert (
        c.get(paths(ids) + "/transactions" + PERIOD).json()[0]["amount"] == "120.0000"
    )
    with sessions.begin() as session:
        original = session.get(FinancialTransaction, UUID(tx_id))
        assert str(original.amount) == "150.0000"
    with pytest.raises(IntegrityError), sessions.begin() as session:
        session.execute(
            text("update amka_financial_transactions set amount=99 where id=:id"),
            {"id": UUID(tx_id)},
        )
    # Moving the effective date across the local reporting boundary changes the period.
    move = correction | {
        "replacement": PAYLOAD
        | {"amount": "120", "occurred_at": "2026-12-29T21:59:59Z"}
    }
    assert (
        c.post(url, json=move, headers={"Idempotency-Key": str(uuid4())}).status_code
        == 200
    )
    assert summary(c, ids).json()["confirmed_count"] == 1
    move["replacement"]["occurred_at"] = "2026-12-29T22:00:00Z"
    assert (
        c.post(url, json=move, headers={"Idempotency-Key": str(uuid4())}).status_code
        == 200
    )
    assert summary(c, ids).json()["confirmed_count"] == 0
    assert (
        c.get(paths(ids) + "/summary?start=2026-12-30&end=2026-12-31").json()[
            "net_recorded_movement"
        ]
        == "120.0000"
    )
    assert (
        c.post(
            url,
            json={"kind": "void", "reason": "Synthetic void"},
            headers={"Idempotency-Key": str(uuid4())},
        ).status_code
        == 200
    )
    assert (
        c.get(paths(ids) + "/summary?start=2026-12-30&end=2026-12-31").json()[
            "has_records"
        ]
        is False
    )
    assert [a["kind"] for a in c.get(url).json()] == [
        "correct",
        "correct",
        "correct",
        "void",
    ]
    assert (
        c.post(
            url, json=correction, headers={"Idempotency-Key": str(uuid4())}
        ).status_code
        == 409
    )


def test_rejected_expired_and_bad_inputs(env):
    sessions, ids, clients, _ = env
    c = clients["owner"]
    pid = propose(c, ids).json()["id"]
    assert c.post(f"/api/v1/proposals/{pid}/reject").status_code == 200
    assert confirmation(c, pid).status_code == 409
    expired = propose(c, ids).json()["id"]
    with sessions.begin() as session:
        session.get(Proposal, UUID(expired)).expires_at = datetime(
            2026, 1, 1, tzinfo=UTC
        )
    assert confirmation(c, expired).status_code == 409
    for invalid in (
        {"amount": 150.0},
        {"amount": "1.00001"},
        {"currency": "USD"},
        {"occurred_at": "2026-12-29T12:00:00"},
    ):
        assert propose(c, ids, PAYLOAD | invalid).status_code == 422
    assert (
        c.get(paths(ids) + "/summary?start=2026-12-30&end=2026-12-29").status_code
        == 422
    )
    assert (
        c.get(paths(ids) + "/transactions" + PERIOD + "&limit=101").status_code == 422
    )


def test_postgres_event_id_uniqueness_and_outbox_rollback(env):
    sessions, ids, clients, _ = env
    c = clients["owner"]
    event = uuid4().hex
    with sessions.begin() as session:
        session.add(
            InboundMessage(
                provider="synthetic", provider_event_id=event, correlation_id=uuid4()
            )
        )
    with pytest.raises(IntegrityError), sessions.begin() as session:
        session.add(
            InboundMessage(
                provider="synthetic", provider_event_id=event, correlation_id=uuid4()
            )
        )
    pid = propose(c, ids).json()["id"]
    # Force an outbox failure at DB boundary, verify the ledger and proposal update roll back.
    with sessions.begin() as session:
        session.execute(
            text("""CREATE FUNCTION amka_test_fail_outbox() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'synthetic failure'; END; $$""")
        )
        session.execute(
            text(
                "CREATE TRIGGER amka_test_rollback BEFORE INSERT ON amka_outbox_events FOR EACH ROW EXECUTE FUNCTION amka_test_fail_outbox()"
            )
        )
    try:
        assert confirmation(c, pid).status_code == 503
        with sessions.begin() as session:
            assert session.get(Proposal, UUID(pid)).state == "pending"
            assert (
                session.scalar(
                    select(func.count())
                    .select_from(FinancialTransaction)
                    .where(FinancialTransaction.business_id == ids["business"])
                )
                == 0
            )
            assert (
                session.scalar(
                    select(func.count())
                    .select_from(AuditEvent)
                    .where(
                        AuditEvent.business_id == ids["business"],
                        AuditEvent.action == "transaction.confirmed",
                    )
                )
                == 0
            )
    finally:
        with sessions.begin() as session:
            session.execute(
                text("DROP TRIGGER amka_test_rollback ON amka_outbox_events")
            )
            session.execute(text("DROP FUNCTION amka_test_fail_outbox()"))
    assert confirmation(c, pid).status_code == 200


def test_database_rejects_cross_business_and_nonpositive_transaction(env):
    sessions, ids, clients, _ = env
    pid = UUID(propose(clients["owner"], ids).json()["id"])
    fields = {
        "proposal_id": pid,
        "actor_id": ids["owner"],
        "direction": "income",
        "amount": "150.0000",
        "currency": "ZAR",
        "occurred_at": CLOCK(),
        "description": "Synthetic test",
        "source": "web",
    }
    from decimal import Decimal

    with pytest.raises(IntegrityError), sessions.begin() as session:
        session.add(
            FinancialTransaction(
                **(
                    fields
                    | {
                        "business_id": ids["other_business"],
                        "amount": Decimal("150.0000"),
                    }
                )
            )
        )
    with pytest.raises(IntegrityError), sessions.begin() as session:
        session.add(
            FinancialTransaction(
                **(fields | {"business_id": ids["business"], "amount": Decimal(0)})
            )
        )
    assert summary(clients["owner"], ids).json()["confirmed_count"] == 0


def test_calendar_reports_and_versioned_reconciliation(env):
    _sessions, ids, clients, _app = env
    owner, viewer, other = (clients[name] for name in ("owner", "viewer", "other"))
    base = paths(ids)
    overview = base + "/reports/overview?period=week&as_of=2026-12-30"
    initial = viewer.get(overview)
    assert initial.status_code == 200, initial.text
    initial = initial.json()
    assert initial["summary"]["period_start"] == "2026-12-28"
    assert initial["summary"]["period_end_exclusive"] == "2026-12-31"
    assert len(initial["daily"]) == 3
    assert all(
        not d["has_records"] and d["recorded_income"] is None for d in initial["daily"]
    )
    assert other.get(overview).status_code == 404

    # 22:30 UTC on 28 December is 29 December in Johannesburg.
    payload = PAYLOAD | {"occurred_at": "2026-12-28T22:30:00Z", "amount": "100.1234"}
    pid = propose(owner, ids, payload).json()["id"]
    tx = confirmation(owner, pid).json()["id"]
    pending = propose(owner, ids, payload | {"amount": "999"}).json()["id"]
    assert pending
    expense = propose(
        owner,
        ids,
        PAYLOAD
        | {
            "direction": "expense",
            "amount": "30.0001",
            "occurred_at": "2026-12-30T05:00:00Z",
        },
    ).json()["id"]
    confirmation(owner, expense)
    report = viewer.get(overview).json()
    assert report["summary"]["recorded_income"] == "100.1234"
    assert report["summary"]["recorded_expenses"] == "30.0001"
    assert report["summary"]["net_recorded_movement"] == "70.1233"
    assert not report["daily"][0]["has_records"]
    assert report["daily"][1]["recorded_income"] == "100.1234"
    assert report["daily"][2]["recorded_expenses"] == "30.0001"
    assert (
        viewer.get(base + "/reports/overview?period=month&as_of=2026-12-30").json()[
            "summary"
        ]["confirmed_count"]
        == 2
    )
    assert (
        viewer.get(base + "/reports/overview?period=today&as_of=2026-12-31").status_code
        == 422
    )

    url = f"/api/v1/transactions/{tx}/reconciliation"
    adjust_url = f"/api/v1/transactions/{tx}/adjustments"
    original = viewer.get(url).json()
    assert original["revision"] == 0 and original["state"] == "original"
    assert original["original"] == original["effective"]
    assert other.get(url).status_code == 404
    correction = {
        "kind": "correct",
        "reason": "Receipt reconciliation",
        "expected_revision": 0,
        "replacement": payload | {"amount": "125.0050"},
    }
    key = {"Idempotency-Key": str(uuid4())}
    response = owner.post(adjust_url, json=correction, headers=key)
    assert response.status_code == 200, response.text
    assert (
        owner.post(adjust_url, json=correction, headers=key).json()["id"]
        == response.json()["id"]
    )
    stale = owner.post(
        adjust_url,
        json={"kind": "void", "reason": "Stale", "expected_revision": 0},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert stale.status_code == 409
    current = viewer.get(url).json()
    assert current["revision"] == 1 and current["state"] == "corrected"
    assert current["original"]["amount"] == "100.1234"
    assert current["effective"]["amount"] == "125.0050"
    assert len(current["adjustments"]) == 1
    assert viewer.get(overview).json()["summary"]["recorded_income"] == "125.0050"
    assert (
        owner.post(
            adjust_url,
            json={"kind": "void", "reason": "Duplicate", "expected_revision": 1},
            headers={"Idempotency-Key": str(uuid4())},
        ).status_code
        == 200
    )
    voided = viewer.get(url).json()
    assert (
        voided["revision"] == 2
        and voided["state"] == "voided"
        and voided["effective"] is None
    )
    assert voided["original"]["amount"] == "100.1234"
    report = viewer.get(overview).json()
    assert (
        report["summary"]["confirmed_count"] == 1
        and report["summary"]["recorded_income"] == "0.0000"
    )
    assert report["daily"][1]["recorded_income"] is None
