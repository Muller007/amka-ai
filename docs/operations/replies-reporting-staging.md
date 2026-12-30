# Reply delivery and reporting staging runbook

AMKA's new Python backend implements reactive messages and deterministic reports. No provider or production account is connected. This is not a real user deployment.

## Prerequisites (all required)

- Follow identity, messaging and capture staging runbooks; require the reviewed service acknowledgement and a separate, current WhatsApp consent version whose notice covers reactive replies, provider lookups/retention and financial report delivery. If notice wording changes, obtain renewed consent and possession proof. The original sandbox remains unchanged.
- Apply reviewed **forward** Alembic migration `0005_amka_replies_reports` on isolated staging; verify schema, database permissions, backup and restore. The migration adds report date columns and delivery metadata only, not a ledger rewrite. Destructive downgrade is for empty test DBs.
- Verify the approved Twilio account and WhatsApp sender, actual message resource fields/creation time and free-form delivery window. Inbound original metadata must be available long enough to resolve the sender; missing or redacted metadata produces no reply, not a guessed destination. Verify provider content discard support for this sender, approved region/cost/retention and request privacy; the provider can process and retain message/address data independently of AMKA. Review appropriate privacy settings rather than assume no retention.
- Configure secrets through a deployment secret manager. No credentials in chat, Git, URL, output or application logs. In addition to the approved ingress configuration:
  - `AMKA_ENABLE_WHATSAPP_OUTBOUND=true`: separately enables the worker; defaults false.
  - `AMKA_TWILIO_OUTBOUND_API_KEY`: approved API Key SID for the same account (`SK...`).
  - `AMKA_TWILIO_OUTBOUND_API_SECRET`: secret for that key. Scope to message read/create with provider-supported minimum permissions. Do not reuse the webhook AuthToken.
- Disable HTTP, SDK, SQL parameter, request body or verbose trace logging (including error collection). Use only coarse event outcomes, request IDs and aggregate metrics. Provider resource lookup retrieves message metadata, and the provider may return other content; never persist or log it. Reply phone/body live only transiently in process.
- Approve actual rates/costs, budget limits and test sender. No production notifications, templates or campaigns. Do not enable flags simply to test the dashboard demo.

## Runtime

After approval, schedule bounded capture then reply worker on trusted worker infrastructure:
```sh
PYTHONPATH=src python -m amka.worker.capture_messages --max-messages 20
PYTHONPATH=src python -m amka.worker.send_replies --max-replies 20 --max-status-checks 20
PYTHONPATH=src python -m amka.worker.purge_messaging
```

These are bounded jobs, not continuous processes. Configure cadence according to measured usage; approximately each minute for synthetic staging, with monitor/alerts and no overlapping uncontrolled job schedules. All flags default off. The dispatcher only consumes capture reply events; ledger confirmed/adjusted audit-outbox events are not sent as messages. No automatic link-ack or unsolicited message; account linking remains verified via authenticated web challenge status. The original route still acknowledges signed inbound messages with empty TwiML. Before activating real users, verify the provider's acceptance and actual device delivery; operator must distinguish accepted versus delivered.

Review the delivery table `amka_outbound_replies` using least-privilege operator tooling, never public endpoints. The `amka_outbox_events.state=sent` means provider accepted or observed delivered/read, not guaranteed handset delivery. `working` reservations are not reclaimed: on interruption after two minutes, mark uncertain. `retry_wait` only follows a metadata lookup failure (safe read) or explicit provider 429, max three attempts. `suppressed` includes stale scope, expired/old event, unverifiable origin and quota. `uncertain` can mean the send was accepted before a timeout/crash, or delivery could not be verified after 24 hours or consent ended. Never requeue or resend uncertain work blindly; investigate provider logs under reviewed access, preserve evidence, ask user to send a fresh command if appropriate. Provider delivery errors never reverse confirmation. Purge also expires pending reply jobs, marks stranded reservations and old accepted records uncertain without needing provider credentials.

A user unlink or withdrawal stops future claims, prepares and status checks; external calls in flight cannot be recalled. The short window and provider validity period limit stale replies but are not a guarantee of no late delivery. Operator must test this boundary and agree the retention policy for status/evidence/tombstones.

## Report and reconciliation API

All requests require existing verified authentication; business membership is checked in PostgreSQL. Responses are no-store.

- `GET /api/v1/businesses/{business_id}/summary?start=YYYY-MM-DD&end=YYYY-MM-DD`: existing explicit inclusive-start/exclusive-end range (1–366 days).
- `GET /api/v1/businesses/{business_id}/reports/overview?period=week&as_of=YYYY-MM-DD`: `today`, `yesterday`, `week`, `month`; as_of optional, defaults to current Johannesburg day; historical as_of cannot be future. Returns summary and per-day data from a single SQL grouping of confirmed nonvoided effective records. Week begins Monday, week/month to-date.
- `GET /api/v1/transactions/{transaction_id}/reconciliation`: original record, current effective record (null if void), state, revision and adjustment history. Available to active viewers, editors and owners; no cross-business access.
- `POST /api/v1/transactions/{transaction_id}/adjustments`: authorized owner/editor only, client supplies UUID Idempotency-Key, reason and `expected_revision` from reconciliation plus replacement fields for correction or void. Stale revision returns 409; same idempotency key and same command returns original adjustment. Legacy clients can omit expected revision, but new dashboard must always provide it. Void and corrections are append-only; no update/delete of original ledger entry. No bank-feed or automatic reconciliation matching.
- Exact money stays decimal strings; no zero when there are no records. Recorded net movement is not profit/balance/tax. No exports or PDF reports in this phase.

WhatsApp exact commands use local receipt day, e.g. `SUMMARY TODAY`, `SUMMARY WEEK`, `SUMMARY MONTH`, `SUMMARY YESTERDAY`; explicit date range is stored before dispatch, effective ledger is queried at render. Captured reviews show details and version-specific confirm/reject/answer commands; a generic yes cannot post. English baseline only. Financial summaries are reactive, not scheduled pushes.

## Staging acceptance checklist

- [ ] Actual dedicated sender/account, correct provider resource fields, short freshness window and queue validity, provider privacy controls.
- [ ] Real authentication, approved current notice/WhatsApp opt-in, cross-tenant/role/context revocation incl. between lookup and send.
- [ ] Synthetic delivery success vs accepted vs delivered; provider 429 retry; timeout/5xx and process restart around send; no duplicate ledger entries or automatic uncertain resend.
- [ ] Provider wrong recipient/receiver/SID, stale draft, expiry, disabled sender, rate limits and capped workload; no raw addresses, secrets or reply texts in logs/outbox/delivery metadata.
- [ ] Exact confirmed totals, void/corrections, local-midnight/month/week boundaries, empty reports, stale concurrent revision, data recovery and performance.
- [ ] Support process for uncertain outcomes, delivery status expiry, alerts for failed/suppressed/uncertain/queue backlog, rate and budget controls; measured latency/load, backup restore and privacy sign-off.
- [ ] Authenticated dashboard, export/data-subject jobs and product/pilot approval remain separate.
