# ADR-0007 — authenticated web dashboard

Status: accepted engineering increment; live provider and pilot approval remain pending.
Date: 2026-12-30

## Decision

Build the blueprint's Next.js/TypeScript dashboard separately at `dashboard/`. Retain the browser-only Vite demonstration and legacy runtime unchanged. Never introduce browser-supplied actor IDs, prototype login or demo financial data into the authenticated client.

Use a reviewed external OpenID Connect confidential web client, authorization-code flow, PKCE S256, state and nonce, signed ID token validation, HTTPS discovery and an audience-scoped access token validated independently by FastAPI. No password, refresh token, ID token or cleartext bearer in browser storage. A short-lived authenticated-encrypted HttpOnly host-only cookie is the browser session; it is capped at 15 minutes and 3,750 encoded characters and is purpose/client/origin bound. A changed key invalidates sessions. The provider and API must support compact JWT access tokens. A future server-side session store may replace the encrypted cookie to support larger tokens, refresh and longer approved sessions.

Only explicitly enumerated application paths and methods are reachable through the same-origin backend-for-frontend. Mutating requests require the configured Origin, JSON where appropriate, bounded bodies and UUID idempotency keys for ledger writes. No arbitrary proxy URL, forwarded caller authorization, cacheable account responses or browser-to-API cross-origin call. FastAPI remains the authority for tenant membership, consent, revocation, review, decimal arithmetic and confirmation. Production CSP uses per-request script nonces, disallows embedding, third-party scripts and remote images.

The dashboard displays reports, confirmed ledger, pending capture, revisions, account/privacy and business/team management. Enrollment and optional provider activation are controlled by backend flags. The display is in English/South African rand for the first development increment.

## Unresolved

Review the actual issuer/audience, JWT type and session claim, key rotation, MFA and recovery, cookie/token size, provider logout (including session invalidation after reauthentication), session replay risk, traffic and request limits, privacy/retention and infrastructure. No live managed identity vendor, sender or database has been selected or provisioned by this increment. No pilot or POPIA compliance claim.
