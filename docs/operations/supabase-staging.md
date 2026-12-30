# Dedicated Supabase database and first-party authentication

Do not reuse the Command Centre, JuulVision or an unrelated project. The private financial database is separate. Setup is for synthetic staging only until user enrollment, privacy/retention, data residency, backups and pilot requirements have been reviewed.

## Database foundation

Create a dedicated project only after cost approval. Production app remains disabled until tested. Prefer a reviewed region and confirm South African cross-border data handling before importing real data. Leave existing databases untouched. Inspect schemas, migrations and available roles. The first install uses the committed Alembic head, **not** an arbitrary SQL recreation of the ledger. Generate the guarded one-shot SQL offline:
```sh
PYTHONPATH=src python scripts/render_supabase_bootstrap.py > /tmp/amka-supabase-bootstrap.sql
```
Inspect and apply only to an empty dedicated project using a reviewed migration transaction. The script creates `amka_private` and the permanent `amka_runtime` NOLOGIN group. All app tables have RLS enabled and only the private backend role is allowed; browser and API roles have no schema/table rights. The Alembic version is tracked in this schema. SQLAlchemy and Alembic support `AMKA_DATABASE_SCHEMA=amka_private`. Keep this schema **unexposed in Data API settings**. Migrations after bootstrap must preserve RLS, revoke public/Data API privileges and grant only the necessary runtime operations, particularly on new tables and functions; review and verify each before applying. The bootstrap is deliberately not idempotent against existing data. Never apply with a database belonging to a different project.

Use an approved secret manager to provision a dedicated minimally privileged login whose only app grant is membership of `amka_runtime`; do not use the database administrator, Supabase secret/service role, or the migration login in the running application. The group itself is NOLOGIN. The login must inherit app grants, not own tables and not have BYPASSRLS/CREATEROLE or privileges on provider-managed schemas. Verify the connection using SSL certificate validation (sslmode=verify-full) and the reviewed direct or session pooler endpoint. The psycopg startup options set `search_path=amka_private,pg_catalog`; confirm compatibility with the chosen connection method. Set AMKA_DATABASE_URL only in backend secret manager. Configure database backups and verify restoration before real records. Never store credentials in Git or chat.

## Authentication configuration

In the dedicated Supabase project, enable email/password with confirmation, disable anonymous sign-in and public signup for an invite-only pilot, and use an asymmetric ES256 signing key. Set JWT expiry to 900 seconds (15 minutes). Keep OAuth server and unused providers disabled. Configure the canonical dashboard URL; no broad wildcard redirect rules. Configure approved SMTP and email verification, invitation, recovery, MFA, rate-limit and abuse controls; the password change/recovery UI is a remaining task. Invite only explicitly approved test accounts and do not create real accounts or send mail during preparation. Verify the public JWKS before configuring FastAPI.

Backend variables (non-secret identifiers, example placeholders only):
```sh
AMKA_DATABASE_SCHEMA=amka_private
AMKA_AUTH_PROFILE=supabase
AMKA_AUTH_ISSUER=https://<project-ref>.supabase.co/auth/v1
AMKA_AUTH_AUDIENCE=authenticated
AMKA_AUTH_JWKS_URL=https://<project-ref>.supabase.co/auth/v1/.well-known/jwks.json
AMKA_AUTH_ALGORITHM=ES256
AMKA_AUTH_SESSION_CLAIM=session_id
```
AMKA rejects other projects, symmetric tokens, ID tokens, anonymous users, OAuth client tokens and non-user roles. The exact subject and session are UUIDs, not editable user metadata. Backend checks AMKA membership, consent, audit and session revocation. Provider-only sign-out may leave an already-issued token valid until expiry; verify provider session lifecycle before real pilot (do not claim instantaneous provider-wide revocation). App logout attempts both AMKA revocation and provider local session logout.

Dashboard server variables:
```sh
AMKA_WEB_AUTH_PROFILE=supabase
AMKA_WEB_ORIGIN=https://<dashboard-host>
AMKA_WEB_API_ORIGIN=https://<backend-host>
AMKA_WEB_SUPABASE_ISSUER=https://<project-ref>.supabase.co/auth/v1
AMKA_WEB_SUPABASE_PUBLISHABLE_KEY=<publishable-key>
AMKA_WEB_SESSION_KEY=<independent-32-byte-base64url-secret>
```
Use only a publishable key, and a separate session encryption secret. Never supply a Supabase secret key. The application uses the official Auth HTTP endpoint from its server, discards refresh token/user object, checks email confirmation from the provider reply and asks the AMKA API to verify the access token before sealing the short-lived HttpOnly cookie. No credentials in browser storage or URL. Server-side password login does not enable public self-registration. Avoid logging request bodies, tokens, cookies or auth response data. The sign-in page stays disabled until the backend is reachable and approved. Supabase hosts the database and Auth; FastAPI still requires a separately approved runtime.

## Verification gates

1. Verify revision and all expected tables; all app tables RLS-enabled and private, no schema/table privilege for anon/authenticated/service_role/authenticator. Test denial using a synthetic public user and role, and approved private connection over TLS. Run advisors and isolate any remaining warnings.
2. Verify actual asymmetric JWT header/claims and exact project JWKS, reject unconfirmed/anonymous accounts, wrong project, revoked/expired/forged sessions and wrong audience. Test backend and dashboard sign-in/logout, invitation, MFA and email recovery with approved synthetic users; no launch until checks pass.
3. Keep enrollment closed and WhatsApp/AI, outbound, exports off until separately reviewed. SQL bootstrap covers current main only; the separate export PR must first be reviewed/merged and its migration independently secured.
4. Review cost and renewals, region, privacy, backup/restore and monitoring. This change does not assert live deployment or regulatory compliance.
