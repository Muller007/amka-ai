"""Emulate the Supabase role boundary on an explicitly disposable PostgreSQL server."""

import os
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.engine import make_url

from amka.infrastructure.database.session import make_sessions

pytestmark = pytest.mark.postgres

PROVIDER_ROLES = ("anon", "authenticated", "service_role", "authenticator")
APP_ROLE = "amka_runtime"


def test_private_install_and_role_boundary(monkeypatch):
    url = os.environ.get("AMKA_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Use an isolated disposable PostgreSQL test DB.")
    parsed = make_url(url)
    assert parsed.host in ("localhost", "127.0.0.1") and parsed.database.startswith(
        "amka_test_"
    )
    # Refuse to run if real provider or app roles already exist on the server.
    with psycopg.connect(
        parsed.set(drivername="postgresql").render_as_string(hide_password=False),
        autocommit=True,
    ) as conn:
        if not conn.execute(
            "SELECT rolsuper FROM pg_roles WHERE rolname=current_user"
        ).fetchone()[0]:
            pytest.skip("This test requires the disposable CI PostgreSQL superuser.")
        roles = PROVIDER_ROLES + (APP_ROLE,)
        existing = conn.execute(
            "SELECT rolname FROM pg_roles WHERE rolname=ANY(%s)", (list(roles),)
        ).fetchall()
        if (
            existing
            or conn.execute("SELECT to_regnamespace('amka_private')").fetchone()[0]
        ):
            pytest.skip("Refuse to alter an existing Supabase-like installation.")
        prepared = []
        installed = False
        try:
            for role in PROVIDER_ROLES:
                conn.execute(
                    psycopg.sql.SQL("CREATE ROLE {} NOLOGIN").format(
                        psycopg.sql.Identifier(role)
                    )
                )
                prepared.append(role)
            source = Path(__file__).resolve().parents[2]
            sql = subprocess.check_output(
                [sys.executable, "scripts/render_supabase_bootstrap.py"],
                cwd=source,
                text=True,
            )
            conn.execute(sql, prepare=False)
            installed = True
            tables = conn.execute(
                "SELECT c.relname, c.relrowsecurity FROM pg_class c "
                "JOIN pg_namespace n ON n.oid=c.relnamespace "
                "WHERE n.nspname='amka_private' AND c.relkind='r'"
            ).fetchall()
            assert len(tables) >= 23
            assert all(enabled for _, enabled in tables)
            for role in PROVIDER_ROLES:
                assert not conn.execute(
                    "SELECT has_schema_privilege(%s, 'amka_private', 'USAGE')", (role,)
                ).fetchone()[0]
                conn.execute(
                    psycopg.sql.SQL("SET ROLE {}").format(psycopg.sql.Identifier(role))
                )
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    conn.execute("SELECT * FROM amka_private.amka_users")
                conn.execute("RESET ROLE")
            conn.execute("SET ROLE amka_runtime")
            assert (
                conn.execute("SELECT count(*) FROM amka_private.amka_users").fetchone()[
                    0
                ]
                == 0
            )
            assert (
                conn.execute(
                    "SELECT count(*) FROM amka_private.alembic_version"
                ).fetchone()[0]
                == 1
            )
            assert not conn.execute(
                "SELECT has_table_privilege(current_user, 'amka_private.alembic_version', 'UPDATE')"
            ).fetchone()[0]
            conn.execute("RESET ROLE")
            monkeypatch.setenv("AMKA_DATABASE_SCHEMA", "amka_private")
            sessions = make_sessions(url)
            try:
                with sessions.begin() as session:
                    from sqlalchemy import text

                    assert (
                        session.execute(text("select current_schema()")).scalar_one()
                        == "amka_private"
                    )
                    assert (
                        session.execute(
                            text("select version_num from alembic_version")
                        ).scalar_one()
                        == ScriptDirectory.from_config(
                            Config(str(source / "alembic.ini"))
                        ).get_current_head()
                    )
            finally:
                sessions.kw["bind"].dispose()
        finally:
            # Only clean up objects this isolated test created.
            if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                conn.execute("ROLLBACK")
            conn.execute("RESET ROLE")
            if installed:
                conn.execute("DROP SCHEMA amka_private CASCADE")
                conn.execute("DROP OWNED BY amka_runtime")
                conn.execute("DROP ROLE amka_runtime")
            for role in reversed(prepared):
                conn.execute(
                    psycopg.sql.SQL("DROP ROLE {}").format(psycopg.sql.Identifier(role))
                )
