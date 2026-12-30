# AMKA 2.0 — Asili Tech

**South Africa first · WhatsApp first · web dashboard · financial management**

AMKA helps informal and micro-business owners record their financial activity and understand it. Its financial source of truth is a deterministic, confirmed ledger; AI may propose an interpretation but cannot commit an entry. This repository is AMKA's canonical home.

## Current status: authenticated dashboard / pre-pilot

The [AMKA 2.0 implementation baseline](docs/architecture/AMKA-2.0-implementation.md) follows the supplied Architecture Design Blueprint. [Accepted product principles](docs/architecture/decisions/ADR-0001-product-principles.md) and [foundation ADR](docs/architecture/decisions/ADR-0002-v2-foundation.md) explain the decisions and remaining gates.

- **Implemented in the new core:** Python 3.12+ / FastAPI / PostgreSQL, reviewed Alembic schema, Decimal money, membership authorization, pending proposals, explicit confirmation, retries, append-only adjustments, deterministic reports and atomic audit/outbox records. Verified external access-token adapter, user enrollment, versioned service acknowledgement and optional WhatsApp consent, revocable sessions and recipient-bound business invitations. Signed Twilio webhook, possession-based linking, business/consent generation checks, durable encrypted inbox and lease/retry/expiry/maintenance controls. Local extraction, optional consent-gated structured AI adapter, version-bound review and clarification, atomic scoped confirmation and worker invocation. Reactive outbound replies using provider-verified original event and consent/role/context checks, durable delivery reservations and status polling, exact calendar reports and versioned reconciliation.
- **Not implemented or deployed:** live managed identity provider, activated WhatsApp sender or verified live provider contract, actual model/provider and live outbound delivery validation, export/data subject jobs, live dashboard hosting, live database, performance and privacy/pilot sign-off.
- **Authenticated dashboard:** `dashboard/` is the Next.js/TypeScript production-target client with provider-hosted sign-in, encrypted sessions, scoped financial views, transaction review/reconciliation, privacy and business settings. No live configuration or deployment. See [dashboard ADR](docs/architecture/decisions/ADR-0007-authenticated-web-dashboard.md) and [staging runbook](docs/operations/dashboard-staging.md).
- **Web companion:** `frontend/` is a responsive local demonstration; fictional data only. It does not connect to the backend.
- **Legacy sandbox:** historical root-level Flask/AI/database files remain for reference and runtime investigation; they are **not** the AMKA 2.0 entrypoint and must not be newly deployed. The existing sandbox has not been changed. The previous README and prototype are preserved in Git history at `0e30c740`.

AMKA does not provide lending, credit scoring, deposit or payment services, tax filings or financial advice. Recorded income minus expenses is net recorded movement, not a bank balance or accounting profit. Missing records mean unknown activity.

## Repository structure

```
amka-ai/
  src/amka/
    domain/                   # deterministic money and time rules
    application/              # contracts and identity/provider-independent ports
    infrastructure/database/  # SQLAlchemy transactional adapter
    infrastructure/auth/      # explicit trusted access-token verifier
    infrastructure/messaging/ # signed provider adapter and encrypted payloads
    infrastructure/extraction/ # optional structured-output provider adapter
    worker/                   # bounded capture, reply dispatch/status polling and maintenance
    api/                      # versioned FastAPI entrypoint
  migrations/                 # Alembic; never create tables at startup
  tests/unit/
  tests/integration/          # isolated PostgreSQL only
  frontend/                   # isolated Vite demo only
  dashboard/                  # authenticated Next.js client
  docs/architecture/          # target blueprint, ADRs, audit and phase gates
  docs/operations/            # runtime investigation
  .github/workflows/
  pyproject.toml
  requirements-v2.lock
```

## Local engineering setup

Use a fresh virtual environment and a disposable PostgreSQL database. Never use the old tracked database, a production DSN, or personal data in development.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-v2.lock
# Configure a newly created, empty local PostgreSQL database.
# Example DSN (synthetic local credentials only):
export AMKA_DATABASE_URL='postgresql+psycopg://amka_test:amka_test@127.0.0.1:5432/amka_test_local'
export AMKA_TEST_DATABASE_URL="$AMKA_DATABASE_URL"
alembic upgrade head
alembic check
python -m pytest
PYTHONPATH=src uvicorn amka.api.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

`/health` is liveness. `/ready` deliberately returns 503 until an identity adapter and the expected database migration are present. Protected APIs return 401 with no trusted authenticated actor adapter; an arbitrary user ID or header **cannot** authorize a request. No demo login is shipped. Integration tests cover both the existing test-only actor injection and cryptographically signed synthetic access tokens, and reject non-loopback or non-test database targets. See [identity ADR](docs/architecture/decisions/ADR-0003-identity-and-consent.md) and [identity staging runbook](docs/operations/identity-staging.md) for configuration and enrollment, consent and membership API contracts. Enrollment remains disabled by default. See the [WhatsApp ADR](docs/architecture/decisions/ADR-0004-signed-whatsapp-ingress.md) and [WhatsApp staging runbook](docs/operations/whatsapp-staging.md) for the signed ingress, link and inbox contract. Ingress and separate contact opt-in default off; no provider or real users configured. See the [capture ADR](docs/architecture/decisions/ADR-0005-extraction-and-confirmation.md) and [capture runbook](docs/operations/capture-staging.md) for review/confirmation and optional AI consent; external model and worker default off. See the [reply/report ADR](docs/architecture/decisions/ADR-0006-secure-replies-and-reporting.md) and [staging runbook](docs/operations/replies-reporting-staging.md); the outbound worker is separately disabled by default, with no live credentials or sends. The destructive downgrade is only for disposable test databases; use reviewed forward migrations against any persistent data.

The API contract is exposed at `/api/v1/openapi.json`. Proposal and adjustment creation require a UUID `Idempotency-Key` header. Confirm/reject uses the scoped proposal ID. Reports take explicit start-inclusive/end-exclusive local dates. Calendar overview supports today, yesterday, week-to-date and month-to-date, with daily data and unknown activity on empty days. Reconciliation exposes original, effective and immutable adjustment history; new clients should send the expected revision to avoid stale edits. No bank matching. Private owner-only CSV export jobs (disabled by default) are described in the [export ADR](docs/architecture/decisions/ADR-0008-private-report-exports.md) and [staging runbook](docs/operations/exports-staging.md).

## Authenticated dashboard

See [dashboard/README.md](dashboard/README.md) for Node 24 setup, build, security tests and the local HTTPS synthetic OIDC/API browser fixture. Sign-in is disabled until the approved identity provider and API are configured. The existing Vite demo remains separate. The AMKA 2.0 web shell is deployed at https://amka-ai-dashboard.vercel.app/; no live backend or identity provider is connected.

## Demo dashboard

```sh
cd frontend
npm ci
npm test
npm run dev
npm run build
```

Vercel preview configuration: `frontend` root, Vite, build `npm run build`, output `dist`. For fictional demo use only. Do not use the legacy prototype as the backend.

## Release gate

Do not onboard real users until the architecture, identity and channel verification, retention/consent, provider signature and retry handling, migration and recovery, privacy/legal, security and capacity gates in the blueprint pass. The previous database artefact was untracked in this branch, not purged from history. Review potential exposure and credentials with the owner before publication; never assume removal is remediation of history.
