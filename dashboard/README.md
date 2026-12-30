# AMKA authenticated web dashboard

This is the production-target Next.js/TypeScript client for AMKA 2.0. The web shell is deployed at https://amka-ai-dashboard.vercel.app/; sign-in requires approved backend and identity settings. The existing Vite demo in `../frontend` is deliberately separate. No fake login, mock financial data or browser storage is available in the application.

## Run locally

Requires Node 24, npm and a reviewed backend/identity provider. With no settings, the app shows a safe setup-required screen.

```sh
npm ci
npm run typecheck
npm test
npm run dev
```

Set environment variables in an ignored `.env.local` or the hosting secret manager (see `.env.example`). See [the staging runbook](../docs/operations/dashboard-staging.md) before configuring sign-in. Never use a live financial account for development.

```sh
npm run build
# Synthetic local HTTPS OIDC/API fixture + production Next.js browser checks:
npx playwright install chromium
npm run test:e2e
# Or use an installed Chromium via PLAYWRIGHT_CHROMIUM_EXECUTABLE.
```

The test fixture signs JWTs with ephemeral keys, checks the authorization code and PKCE verifier, and simulates API authorization, financial records and revocation; no real provider, PostgreSQL or external messages are involved. The FastAPI repository tests independently exercise the real backend and isolated PostgreSQL schema. Do not interpret fixture success as live integration or production sign-off.

## Features and limits

- Provider-hosted sign-in; versioned notice acknowledgement and optional channel/AI consent; business creation, invitation redemption and owner-managed membership.
- Business-scoped overview, confirmed transaction list, explicit proposal confirmation, review of WhatsApp drafts and append-only correction/void history.
- Exact decimal-string display, Johannesburg date boundaries, unknown activity distinct from recorded zero, no interpretation as bank balance or profit.
- Server-only access token in encrypted, HttpOnly, host-scoped Secure cookie in HTTPS; max 15-minute local session, no refresh token or browser bearer. Access tokens must fit the conservative encrypted cookie limit. Provider MFA, account recovery, refresh/server-side session storage, rate controls and full logout behavior require approved integration.
- Owner-only private financial CSV requests and status, explicit download and cancellation with a one-hour expiry; backend export flag defaults off. See [exports staging](../docs/operations/exports-staging.md). No account deletion automation or live external provider activation.
