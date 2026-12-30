# AMKA identity staging runbook

## Status and environment contract

This change contains the server-side identity and consent APIs and additive migration
`0002_amka_identity`. All tests use ephemeral, synthetic accounts; no live account,
database or messaging provider is configured. The existing Vite demo remains fictional and isolated.

Configure a prospective managed OAuth/OIDC provider on **staging**, only after owner
approval. It must issue **access tokens** with header type `at+jwt` (or
`application/at+jwt`), the configured audience unique to AMKA API, stable opaque
`sub`, `iss`, integer `iat` and `exp`, plus stable `sid` or `session_id`.
Tokens must come only from authenticated, non-anonymous verified user sessions;
configure that at the provider. A token lifetime cap of 15 minutes is enforced.
An ID token is not an API access token. Some providers (including particular
Supabase configurations) do not emit this exact contract; implement and test a
provider-specific, mutually exclusive verification profile rather than weakening
the generic verifier. Do not use a shared HS256 signing secret.

Example (nonfunctional example URLs, never production credentials):

```sh
export AMKA_AUTH_ISSUER='https://identity.example.test'
export AMKA_AUTH_AUDIENCE='https://api.amka.example.test'
export AMKA_AUTH_JWKS_URL='https://identity.example.test/jwks'
export AMKA_AUTH_ALGORITHM='RS256' # or ES256, according to reviewed issuer
export AMKA_AUTH_SESSION_CLAIM='sid'
export AMKA_PRIVACY_NOTICE_VERSION='draft-1'
export AMKA_PRIVACY_NOTICE_URL='https://amka.example.test/privacy/draft-1'
export AMKA_ENABLE_ENROLLMENT='false'
export AMKA_ENABLE_WHATSAPP_OPT_IN='false'
```

Enrollment and WhatsApp consent collection are separately disabled by default.
An affirmative enablement requires an explicit non-draft version and published,
reviewed HTTPS notice, not just a renamed draft. Keep immutable notices and never
reuse a version for changed wording. `/ready` verifies the app has configured
identity/privacy and the expected DB revision; it does not certify provider
availability. The first actual authentication fetches JWKS, caches keys for up
to five minutes and fails closed on errors. Rotate signing keys with overlap
and verify new keys before removing old ones. Use separate DB migration and
least-privilege runtime credentials (no DDL/TRUNCATE/trigger-bypass privileges).
Do not expose raw SQL or bearer tokens in application, proxy or observability logs.

## Client and API sequence

All protected requests send `Authorization: Bearer <access-token>` over HTTPS.
The future web client should use managed authorization code + PKCE and a
server-side session or backend-for-frontend with HttpOnly/Secure/SameSite cookies,
CSRF protection and provider logout. Never persist an access token in localStorage,
sessionStorage, URLs, analytics, chat transcripts or logs. Account creation,
email verification, credential recovery and MFA are the provider's responsibility;
they are not implemented by the Vite demo.

| Route (under /api/v1) | Purpose / access |
| --- | --- |
| GET /privacy/notice | Public current version, notice URL, availability flags |
| POST /onboarding | Signed token + `{"notice_version":"...", "acknowledged":true,"preferred_locale":"en-ZA"}`; creates a stable user and consent atomically |
| GET /me | Current enrolled, notice-acknowledged user; returns internal UUID |
| GET /me/consents | Own acknowledgement/consent history, even after withdrawal |
| POST /me/consents | Explicit acceptance of current service notice; idempotent while active |
| POST /me/consents/whatsapp | Optional `{"notice_version":"...", "consented":true}`; only if separately enabled |
| POST /me/consents/{record_id}/withdraw | Withdraw one's own specified record; retains history |
| POST /me/logout | Revoke current AMKA session; also sign out at provider in future client |
| GET /businesses | Active memberships only |
| POST /businesses | Create business and owner; UUID Idempotency-Key + display_name/business_type |
| PUT /businesses/{id} | Owner edit business profile; ZA/ZAR/Johannesburg fixed for pilot |
| GET /businesses/{id}/members | Owner-only member list |
| POST /businesses/{id}/invitations | Owner supplies recipient's voluntarily shared AMKA UUID and viewer/editor role; invite token shown once |
| POST /invitations/redeem | Intended authenticated recipient submits `{"token":"..."}` in request body |
| POST /businesses/{id}/invitations/{invite_id}/revoke | Owner revokes unused invitation |
| PUT /businesses/{id}/members/{member_id}/role | Owner changes active non-owner to editor/viewer |
| POST /businesses/{id}/members/{member_id}/disable | Owner disables non-owner and invalidates their unused invitations |

Share invites by an approved private channel, not a public URL. An invitation
does not create an account or bypass enrollment. Reissuing an invitation invalidates
previous unused invitations for the recipient. Disable/reinvite to restore a member.
No public user directory or self-promotion/ownership transfer. Wrong recipient,
expired, revoked and replayed tokens return generic not-found. Business/invitation
access is scoped by active membership and role, not caller-provided identifiers.

`401`: invalid/missing/expired token or local session; `403`: enrollment or notice
required/forbidden; `404`: inaccessible resource; `409`: stale version or conflicting
state; `422`: invalid contract; `503`: database or key service unavailable.
All API responses are no-store and application logs contain route templates,
correlation IDs, status and duration only. In-flight requests authorized before a
logout/withdrawal can finish; subsequent requests are refused. Provider account
disabling, recovery, all-device logout and immediate provider key revocation require
provider integration and tested operational procedures.

## Before enabling actual enrollment

- [ ] Choose provider, isolated staging database and region; no costs or live changes without owner approval.
- [ ] Review privacy notice and data-processing legal bases, retention and data-subject workflow; publish versioned immutable documents.
- [ ] Verify provider-issued asymmetric tokens, distinct audience, stable session ID, login, verification, sign-out, recovery, reauthentication and MFA as applicable.
- [ ] Verify TLS, request-size/time limits, throttling (especially login, onboarding, invitation redemption), gateway logs/redaction, DB role separation, alerting, backup and recovery. No rate-limit claim for the application alone.
- [ ] Build and test authenticated dashboard/onboarding UI and secure client session integration; Vite demo stays disconnected.
- [ ] Test invitation expiry, session refresh/rotation, stale notice, access/revocation and cross-tenant isolation in staging.
- [ ] Security review and pilot approval; only then enable enrollment.
- [ ] WhatsApp next: official signed webhooks, provider event ID deduplication, separate possession challenge bound to authenticated AMKA UUID, HMAC-based phone identifier, revocable channel link, contact consent and membership checks on every message, safe confirmation, queue/outbox deduplication and retries. Do not alter the sandbox or enable contact consent until that scope and notice are approved.

For the local test environment only, run `alembic upgrade head && alembic check`
then `pytest -q tests` against an isolated loopback database whose name starts
`amka_test_`. Only round-trip migrations on an empty disposable database.
