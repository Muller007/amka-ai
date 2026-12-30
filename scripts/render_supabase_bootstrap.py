"""Render one reviewed first-install migration from the exact AMKA Alembic head.

This script is offline-only. Review output and verify a dedicated empty project
before applying it; never run it on an existing installation or other project.
"""

import os
import subprocess
import sys

PREFIX = """BEGIN;
CREATE SCHEMA amka_private;
REVOKE ALL ON SCHEMA amka_private FROM PUBLIC, anon, authenticated, service_role, authenticator;
CREATE ROLE amka_runtime NOLOGIN NOINHERIT NOBYPASSRLS NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
GRANT USAGE ON SCHEMA amka_private TO amka_runtime;
ALTER ROLE amka_runtime SET search_path = amka_private, pg_catalog;
SET LOCAL search_path = amka_private, pg_catalog;
ALTER DEFAULT PRIVILEGES IN SCHEMA amka_private REVOKE ALL ON TABLES FROM PUBLIC, anon, authenticated, service_role, authenticator;
ALTER DEFAULT PRIVILEGES IN SCHEMA amka_private REVOKE ALL ON SEQUENCES FROM PUBLIC, anon, authenticated, service_role, authenticator;
ALTER DEFAULT PRIVILEGES IN SCHEMA amka_private REVOKE ALL ON FUNCTIONS FROM anon, authenticated, service_role, authenticator;
"""
SUFFIX = """
REVOKE ALL ON ALL TABLES IN SCHEMA amka_private FROM PUBLIC, anon, authenticated, service_role, authenticator;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA amka_private FROM PUBLIC, anon, authenticated, service_role, authenticator;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA amka_private FROM PUBLIC, anon, authenticated, service_role, authenticator;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA amka_private TO amka_runtime;
REVOKE INSERT, UPDATE ON amka_private.alembic_version FROM amka_runtime;
GRANT DELETE ON amka_private.amka_inbound_payloads TO amka_runtime;
DO $rls$
DECLARE t record;
BEGIN
  FOR t IN SELECT tablename FROM pg_catalog.pg_tables WHERE schemaname = 'amka_private'
  LOOP
    EXECUTE format('ALTER TABLE amka_private.%I ENABLE ROW LEVEL SECURITY', t.tablename);
    EXECUTE format('CREATE POLICY amka_backend_only ON amka_private.%I TO amka_runtime USING (true) WITH CHECK (true)', t.tablename);
  END LOOP;
END;
$rls$;
COMMIT;
"""


def render():
    env = os.environ | {
        "AMKA_DATABASE_URL": "postgresql+psycopg://localhost/amka_private",
        "AMKA_DATABASE_SCHEMA": "amka_private",
    }
    output = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        env=env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if not output.startswith("BEGIN;") or not output.endswith("COMMIT;"):
        raise RuntimeError("Expected a single offline Alembic transaction.")
    if output.count("BEGIN;") != 1 or output.count("COMMIT;") != 1:
        raise RuntimeError("Unexpected multiple migration transactions.")
    return PREFIX + output.removeprefix("BEGIN;").removesuffix("COMMIT;") + SUFFIX


if __name__ == "__main__":
    print(render())
