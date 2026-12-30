# Secure WhatsApp staging runbook

## Deployment gate

The new AMKA 2.0 API has a Twilio-compatible signed ingress endpoint and encrypted inbox.
The existing Flask/Twilio sandbox is unchanged. No provider account, keys, live database,
incoming message or outgoing message were used in development. Do not redirect the
sandbox to this endpoint until the provider, privacy and staging gates below are approved.
The frontend remains fictional; the routes below are a real API contract, not a live login UI.

1. Follow [identity staging](identity-staging.md) to configure a reviewed managed identity provider, isolated PostgreSQL and actual authentication. Review actual retention, purpose-specific notice and separate opt-in wording. Use a versioned immutable notice URL.
2. Apply reviewed forward migration `0003_amka_whatsapp` on staging; check schema and recovery. Never run downgrade on persistent data.
3. Confirm the actual deployment and sandbox runtime using [runtime entrypoint investigation](runtime-entrypoint-investigation.md). Use a dedicated staging Twilio account/sender where approved; don't change the existing sandbox until validated. Ensure only an approved account and receiver are configured.
4. Set TLS/HTTPS, exact external path, request size/time limits and rate limits upstream; no request/response bodies, auth headers, link codes, raw addresses or secrets in logs. Separate DB schema-owner and least-privilege runtime roles; forbid update/delete of replay tombstone identity fields and TRUNCATE/trigger bypass. Disable proxy redirects and ensure canonical webhook URL.
5. Store secrets in the deployment secret manager. Configure test credentials privately; no secret values in Git, chat, logs or screenshots. Follow provider key rotation and test with fresh keys in staging. Keep identity issuer and token signing configuration separate from Twilio credentials.
6. Schedule payload purge (see below) and verify backlog, alerting, replay and recovery; do not enable ingress until these work. Set actual retry policy for 5xx/timeouts in Twilio per https://www.twilio.com/docs/usage/webhooks/webhooks-connection-overrides. Verify provider retry behavior in staging. Do not blanket-retry invalid signatures or malformed requests.
7. After security review, explicit owner approval, reviewed notices and staging tests, enable both flags. Never activate enrollment or contact opt-in merely to test the demo.

## Environment variables

| Setting | Purpose |
|---|---|
| `AMKA_ENABLE_WHATSAPP_INGRESS` | Defaults false; explicit true requires every setting below |
| `AMKA_ENABLE_WHATSAPP_OPT_IN` | Defaults false; must be enabled separately under reviewed privacy policy |
| `AMKA_TWILIO_WEBHOOK_URL` | Exact HTTPS URL ending in `/api/v1/webhooks/whatsapp/twilio`, no query or fragments (e.g. https://api.example.test/api/v1/webhooks/whatsapp/twilio) |
| `AMKA_TWILIO_ACCOUNT_SID` | Approved account SID |
| `AMKA_TWILIO_WHATSAPP_RECEIVER` | Approved WhatsApp address in `whatsapp:+...` format |
| `AMKA_TWILIO_AUTH_TOKEN` | Approved provider signing token, current supported Twilio AuthToken scheme |
| `AMKA_WHATSAPP_SUBJECT_KEY` | Independent 32 random bytes, base64 encoded; stable keyed number lookup |
| `AMKA_WHATSAPP_PAYLOAD_KEY` | Different 32 random bytes, base64 encoded; encrypt transient text |
| `AMKA_WHATSAPP_PAYLOAD_KEY_ID` | Explicit nonsecret identifier of the active payload encryption key |

Generate keys separately using a trusted secret manager's cryptographic random generator.
Do not reuse Twilio credentials or the subject key as encryption keys. No live token or number is included in the new implementation; tests use synthetic values. Rotate payload keys only after securely draining/purging old inbox
items or implementing an approved key ring. Subject-key/account/receiver changes require
review and re-verification/migration to prevent unintended identity reassignment.

## Account linking API (authenticated web client)

All requests use existing verified access tokens and no-store responses.

1. Read `GET /api/v1/privacy/notice` and acknowledge the latest notice. Separately opt in with `POST /api/v1/me/consents/whatsapp`, body `{"notice_version":"current-version","consented":true}`.
2. Select an authorized business from `GET /api/v1/businesses`. Send `POST /api/v1/me/whatsapp/challenges` with `{"phone":"+E164_NUMBER", "business_id":"BUSINESS_UUID"}`. Returns a one-time `command`, destination `receiver`, `challenge_id` and expiration. Do not log or persist the command in a browser URL. Display safely in authenticated UI for the user to copy to WhatsApp. At most five new challenges/hour, with at least 30 seconds between requests. Replacing a challenge cancels the previous one.
3. User sends that exact `LINK <code>` command from the intended number to the approved receiver. The signed provider webhook verifies possession. Never ask a user to send their account password, access token or provider secret.
4. Poll `GET /api/v1/me/whatsapp/challenges/{id}` for status and the verified `channel_id`. Wrong sender, stale proof, missing consent/session, role change or already-owned number cannot verify. This endpoint does not disclose the number or another account.
5. `GET /api/v1/me/whatsapp/channels` returns only the caller's links, active status and selected business. To change context, `PUT /api/v1/me/whatsapp/channels/{id}/business` with an active authorized business UUID. A context change invalidates queued work from the previous context. Role/status changes invalidate the old proof even if membership is restored; obtain a fresh link from the same number.
6. `POST /api/v1/me/whatsapp/channels/{id}/unlink` revokes a link and outstanding proof for the number; consent withdrawal via `POST /api/v1/me/consents/{id}/withdraw` stops future routing and claims. Re-opt-in does not reactivate the old link without renewed possession proof. An already-running request/worker may have received text before revocation; future financial handling must recheck scope and consent before effects. Phone reassignment between accounts is not automatic, even after unlink; support/recovery design remains an approval gate.

## Webhook and queue

`POST /api/v1/webhooks/whatsapp/twilio` accepts only provider form POST with
`X-Twilio-Signature` and all received parameters passed unmodified to the SDK.
It uses the configured URL, not the external Host header, and verifies account and
receiver. It streams at most 16 KiB, reads within five seconds, accepts at most 4 KiB
of plain text and no attachments/interactive/location payloads. Invalid signature or
wrong account returns 403; malformed form 400; oversized 413; unavailable/overload 503.
Use body limit, rate limit and timeouts at the gateway as well.

A valid provider event is written atomically with either completed link proof or encrypted
authorized queue item (or minimal ignored-event marker). Only after commit does the API
return 200 with empty `<Response/>`. Repeated MessageSid returns the same acknowledgement
without repeating work. Duplicate and outcome metrics use correlation IDs and coarse
dispositions only. Twilio does not normally provide a message creation timestamp; event
IDs prevent repeated delivery, but do not assert freshness of a first-seen event.
Do not expire the replay markers without a security and retention review.

The trusted in-process `PostgresMessaging.claim()` API leases a decrypted work item
to a future handler; it has no public plaintext endpoint. It rechecks the user,
verified channel, exact opt-in/notice records, active membership and generation, business
context and expiry. A stranded lease is reclaimable after 60 seconds. `finish(message_id,
lease_id, retry=True)` schedules retry with 30/60-second backoff, three attempts maximum;
stale leases cannot finish subsequently claimed work. Completed/expired/failed work
removes the ciphertext and keeps minimal event metadata. The [capture worker](capture-staging.md) now consumes this port and atomically finishes scoped review/confirmation. Never assume a lease is financial authority; no live worker or external provider is configured. The [reply/report worker](replies-reporting-staging.md) implements reactive sends and provider status polling, disabled by default. Actual delivery, templates/status webhooks and authenticated UI are pending.

### Cleanup and operational controls

Run this command periodically (e.g. every minute in staging, approved runtime scheduler):
```sh
PYTHONPATH=src python -m amka.worker.purge_messaging
```

Requires **only** the approved AMKA database connection, and purges up to 1,000
expired payloads per run. Alert if expired count/backlog persists; set the schedule/cap
to measured workload. No body can be claimed after the 24-hour default expiry. The
maintenance job must run to physically remove expired ciphertext; erasure in backups
requires a reviewed backup and retention plan. Authorization-invalid jobs are removed on
claim, otherwise expire; no real data retention policy is implied by this provisional
24-hour choice. Monitor signature failures, malformed requests, duplicate/ignored events,
queue latency, retries/exhaustion, crypto errors, database saturation and cleanup failures.
The soft global cap can overshoot under concurrent distinct users; enforce global rate limits.
No actual Twilio sender, hosting, scheduled purge or outbound worker has been configured yet. The reply/report runbook describes the new bounded CLI.

### Staging acceptance checklist

- [ ] Confirm issuer/audience, verified account, member role, consent version and TLS.
- [ ] Verify real provider signature against exact canonical HTTPS URL; use account/receiver test only.
- [ ] Confirm no request body, code, phone, token or text in logs, traces, queue metadata or error responses.
- [ ] Forged/oversized/duplicate/wrong-recipient webhook and failed DB retry.
- [ ] Wrong-number, concurrent, expired and revoked account-link challenge, rotation and context/member revocation.
- [ ] Queue lease restart, retry, overload, expiry and scheduled purge; verify encrypted backup and restoration.
- [ ] Measure webhook p95 against blueprint goal, document actual retry policy, alerting, SLO and legal approval.
- [ ] Approve next capture/confirmation and outbound-dispatch phase before connecting real users.
