import pytest
from fastapi.testclient import TestClient

from amka.api.main import create_app
from amka.infrastructure.database.session import database_url


def test_default_app_is_live_but_never_authenticates_clients(monkeypatch):
    monkeypatch.delenv("AMKA_DATABASE_URL", raising=False)
    client = TestClient(create_app())
    assert client.get("/health").json()["status"] == "alive"
    assert client.get("/ready").status_code == 503
    r = client.get(
        "/api/v1/me", headers={"X-User-ID": "anything", "Authorization": "Bearer test"}
    )
    assert r.status_code == 401
    assert r.headers["Cache-Control"] == "no-store"
    assert r.json()["error"]["request_id"] == r.headers["X-Request-ID"]


def test_configuration_rejects_sqlite_and_implicit_driver():
    for url in ("sqlite:///file.db", "postgresql://a@localhost/db"):
        with pytest.raises(ValueError):
            database_url(url)
