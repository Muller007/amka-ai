# Authenticated dashboard staging checklist

Use synthetic users, an isolated staging PostgreSQL database and a staging-only identity client. Do not connect the historical sandbox or use real financial/phone data yet.

## 1. Configuration

- Agree identity provider, exact HTTPS issuer, JWKS URI, signing algorithm, JWT access token type `at+jwt`, stable session claim, API audience and recovery/MFA policy using [identity-staging.md](identity-staging.md). Verify interoperability with the real API before enabling enrollment.
- Register an exact callback `https://<approved-dashboard-host>/auth/callback`; code flow only, PKCE S256, confidential client, client_secret_basic, HTTPS, `openid` scope. Provider must produce a verified ID token and a compact JWT access token authorized for the AMKA API. Test whether RFC 8707 resource or provider-specific audience parameter is supported.
- Set the following from reviewed secret/config management. No `NEXT_PUBLIC_` equivalents.

| Dashboard setting | Expected value |
|---|---|
| AMKA_WEB_ORIGIN | Exact canonical HTTPS dashboard origin (no subpath) |
| AMKA_WEB_API_ORIGIN | Exact approved HTTPS FastAPI origin (no subpath) |
| AMKA_WEB_OIDC_ISSUER | Exact issuer matching FastAPI configuration |
| AMKA_WEB_OIDC_CLIENT_ID | Approved confidential OIDC client ID |
| AMKA_WEB_OIDC_CLIENT_SECRET | Secret-manager value, never commit |
| AMKA_WEB_API_AUDIENCE | Exact configured FastAPI audience |
| AMKA_WEB_SESSION_KEY | Independent random 32 bytes, canonical base64url without padding |
| AMKA_WEB_OIDC_AUDIENCE_PARAMETER | resource (default) or audience after provider verification |
| AMKA_WEB_PROVIDER_LOGOUT | false by default; true only after verifying approved RP logout endpoint/client_id and registered post-logout redirect |

Generate a session key on the approved admin device or secret manager using `node -e "process.stdout.write(require('node:crypto').randomBytes(32).toString('base64url'))"`. Do not paste it in chat, commit or logs. Rotate by replacing the secret; all existing web login/session cookies expire immediately. The browser holds an encrypted session cookie, not plaintext OAuth credentials; protect the secret. Short sessions require sign-in again rather than refresh. Disable access logs for OAuth callback query strings and redact cookies/Authorization. Configure a request-size limit, rate limiting, strict TLS/HSTS, trusted proxy policy, secret rotation and monitoring at the hosting edge. Do not expose the backend's DB/admin network.

## 2. Gates before inviting pilot users

1. Run migrations and readiness checks on an isolated database. Keep enrollment, optional AI, WhatsApp opt-in and outbound dispatch closed until separately reviewed.
2. Verify identity discovery, state/nonce and invalid callback, successful/failed enrollment, expired/revoked token and logout. Confirm signed-token signature/issuer/audience/session checks, provider forced reauthentication, provider session renewal and actual logout semantics. Test multiple browser tabs, cookies and key rotation.
3. Verify owner/editor/viewer and cross-tenant denials including direct API requests, not only hidden controls. Review exact money/unknown activity, report ranges, proposal retries, stale review or adjustment revision and reconciliation. Test notice withdrawal and subsequent consent/link revocation.
4. Validate the real WhatsApp linking, consent, reply/status, retry and purge lifecycle only against an approved staging sender using synthetic test participants; no automatic production activation.
5. Complete privacy, retention/export/data subject processes, backup restore, observability, security, performance, accessibility and pilot go/no-go review. Do not call this production-ready before these gates pass.

The local browser smoke test runs a production Next.js build behind an ephemeral local HTTPS edge with a synthetic signed OIDC provider and API fixture; it proves browser integration within that fixture, not actual provider compatibility. The backend's separate isolated PostgreSQL test suite exercises its authoritative business rules.
