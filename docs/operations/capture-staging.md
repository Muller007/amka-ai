# Transaction capture and confirmation — staging runbook

## What is ready

The new AMKA 2.0 backend interprets authorised text from the encrypted WhatsApp inbox
into a draft, requests missing information one field at a time, and commits a ledger
entry only after explicit confirmation of the current review. No live integration is
enabled. The legacy sandbox and fictional Vite dashboard remain unchanged.
Read [identity staging](identity-staging.md), [WhatsApp staging](whatsapp-staging.md),
and [the capture ADR](../architecture/decisions/ADR-0005-extraction-and-confirmation.md).

Review and apply forward migration `0004_amka_capture` to an isolated staging database.
It adds draft, outcome and external-attempt records and explicit time precision.
Never run destructive downgrades on persistent data. Existing web/proposal routes
continue to support explicit timestamp-precision entries.

## Safe review sequence

For a verified owner/editor with a current notice, WhatsApp contact consent and
active linked business, an example signed message:
`I sold goods worth R250.25 today`.

1. Secure ingress commits encrypted inbox event. Acknowledge only after durable receipt.
2. Worker interprets candidate. Simple explicit English statements use local rules.
   Optional external AI is a candidate-only fallback, subject to its separate consent,
   cost and privacy reservation. Model output is validated against the original message.
3. A complete, grounded candidate becomes a pending **capture draft**, not a confirmed
   ledger proposal/transaction. Example amount `250.2500`, type income, currency ZAR,
   date in Africa/Johannesburg and description `goods`. If unsure it asks one clear
   question, not guessing or silently posting. Reporting requests are marked for the later
   reporting workflow, not answered by the model.
4. Review the exact fields and current opaque `review_ref`. A user may answer the
   current question, edit all fields, reject, or explicitly confirm. Every correction
   rotates the reference so a prior confirmation cannot apply to changed values.
5. When authorised and still valid, confirmation creates a ledger proposal,
   transaction, audit and outbound event atomically with inbox completion. Replays
   return the same state and never post a second transaction. Pending drafts expire
   after 30 minutes; confirmed, rejected and expired draft fields are cleared.

### Authenticated API

All capture URLs use the existing verified bearer access token and current notice;
the acting user must be the draft creator with current write access and the same
verified channel, generation, selected business and contact consent record.
Prefix: `/api/v1/businesses/{business_id}/capture/drafts`.

| Method and suffix | Behavior |
| --- | --- |
| GET (collection) | Last 50 scoped drafts (no cross-user/tenant data) |
| GET `/{draft_id}` | Current state, exact fields, question and review reference |
| PUT `/{draft_id}` | `{"review_ref":"UUID","fields":{"direction":"income","amount":"250.25","currency":"ZAR","occurred_on":"YYYY-MM-DD","description":"goods"}}` |
| POST `/{draft_id}/answer` | `{"review_ref":"UUID","answer":"R250.25"}` (current requested field) |
| POST `/{draft_id}/confirm` | `{"review_ref":"UUID"}` |
| POST `/{draft_id}/reject` | `{"review_ref":"UUID"}` |

For a current linked WhatsApp sender, exact command text in a signed inbound message:
- `ANSWER <review_ref> <value>` — current one-field question; date answer must be ISO,
  amount must explicitly carry R/ZAR, direction income/expense, short description.
- `CONFIRM <review_ref>` — only a complete pending review.
- `REJECT <review_ref>` or `CANCEL <review_ref>` — reject pending/clarification.
A bare yes, model-suggested action or malformed control cannot post. No outbound
provider sends yet; staging review uses the authenticated API to see the command
and contents. No public endpoint exposes plaintext queue items, provider model output
or external extraction credentials.

Date-only WhatsApp entries report `time_precision="date"`; the timestamp column is
Johannesburg local midnight converted to UTC for date filtering, not a claim that
a transaction actually occurred at midnight. Today/yesterday are anchored to AMKA's
receipt day, because normal Twilio messages do not supply signed creation time.
The user reviews the date. Confirmed totals use exact NUMERIC(19,4), never model math.

## Worker configuration

Local deterministic extraction does not require an AI API key or incur model calls.
The messaging/identity flags and settings from the prior runbooks are still required
for staged worker consumption. The new flags default to false.

| Variable | Purpose |
| --- | --- |
| `AMKA_ENABLE_CAPTURE_WORKER` | Explicitly enable the bounded trusted worker command |
| `AMKA_ENABLE_AI_OPT_IN` | Allow separate optional consent only with reviewed versioned notice |
| `AMKA_ENABLE_EXTERNAL_EXTRACTION` | Enable external model adapter; default false |
| `AMKA_OPENAI_API_KEY` | Approved project-mounted secret, never in Git/browser/logs/chat |
| `AMKA_OPENAI_MODEL` | Explicit reviewed model ID supporting Responses Structured Outputs |

In reviewed staging only, opt in through `POST /api/v1/me/consents/ai` with
`{"notice_version":"current-version","consented":true}`. This is optional; leaving it
off allows local capture. Withdrawal through the existing own-consent endpoint stops
new reservations; a provider request already sent cannot be recalled, but its returned
result is ignored if consent changed before completion. Configure both external flags
and the user grant before a provider call is possible. Choose the approved model,
provider data-processing terms and region/retention explicitly; no default model or
live credential is embedded. OpenAI `store=false` requests do not guarantee zero retention;
review https://developers.openai.com/api/docs/guides/your-data. The heuristic
identifier/credential filter is conservative and not a complete anonymization system.
Do not send real financial/private text until privacy, security, provider and pilot
review is signed off.

Trusted operator command (do not enable against production yet):
```sh
PYTHONPATH=src python -m amka.worker.capture_messages --max-messages 10
```
Bounded batch 1–100. Inbox lease lasts at most 60s; model SDK timeout 12s, no SDK
retries; queue retries at 30/60-second backoff up to three attempts, then safe
local fallback. Reserve at most 20 external attempts/user/hour and 200 across the
deployment/rolling day (including failed/crashed calls). DB advisory lock serializes
the global budget; costs still depend on selected model and provider settings.
Set provider project limits/alerts and review cost per confirmed transaction.
The command is not scheduled automatically. Crash recovery uses existing leases;
a failed SQL transaction cannot commit a financial transaction without its audit and
outbox records. Run the periodic maintenance command from WhatsApp staging;
it now also clears expired unconfirmed draft fields. Review backup erasure and
metadata retention separately. No raw prompts, bodies, model output or phone numbers
in application logs. Monitor coarse capture outcomes, stale reviews, clarification,
confirmed count, external attempt totals and queue lag; judge quality on reviewed
synthetic and approved evaluation examples before expanding languages or use.

## Production gates

- [ ] Managed identity and actual provider contract verified; review actual consent and privacy notice including AI processing.
- [ ] TLS, secret manager, gateway throttling, least-privilege DB roles, backup/restore and scheduled workers/cleanup verified.
- [ ] Define actual supported languages, benchmark amount/direction/date accuracy and safe refusals, prompt-injection tests and cost budget.
- [ ] Implement and review outbound dispatcher to render scoped, current review/clarification/confirmation responses from outcome records; authorize again at send and use validated delivery/idempotency. Do not send stale review codes or leak other users' business data. No live provider sends in this phase.
- [ ] Authenticated dashboard review UX, reporting commands, production-like concurrency, provider timeouts and cost/latency testing.
- [ ] Owner approval and staged pilot go/no-go. No lending, payment processing, credit scoring, or AI financial advice.

The local baseline is intentionally narrow and does not claim reliable multilingual
extraction or calibrated model confidence. Explicit user confirmation is mandatory
even for highly grounded results. Human review is the authority, not the model.


## Reply/report follow-up

See [secure reply and reporting staging](replies-reporting-staging.md) for the separately disabled reactive outbound worker, delivery polling, explicit summary commands, calendar API and versioned reconciliation. No live provider or worker has been activated.
