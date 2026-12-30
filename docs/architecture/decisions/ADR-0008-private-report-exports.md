# ADR-0008 — private financial report exports

Status: engineering increment; production activation remains blocked on staging review.
Date: 2026-12-30

## Decision

Use an authenticated, owner-only job API and a bounded private background worker. The job is bound to the business, requesting user, membership access generation and exact active service-notice record; permissions and notice are rechecked at processing, status, cancellation and download. Re-acknowledging a withdrawn notice does not restore old export access. Authenticated requests require the signed-token identity adapter, not a supplied actor ID.

Generate the CSV from a single query over the effective confirmed ledger, with an exact-decimal summary derived from those same rows. Include local date precision and the generation time; exclude pending proposals, voided transactions, raw messages, phone numbers, and identity information. A report reflects the ledger when processed, not when requested. Description fields are neutralized as spreadsheet text; instruct users to import decimal fields as text if full precision is needed. No report is a tax statement or account balance.

For the bounded MVP, store AES-256-GCM encrypted content in PostgreSQL (independent 32-byte key, random nonce, scope-bound associated data). This replaces an external object store and shareable signed URL with an authenticated POST through the private web API. No external storage charges or URL/signed-link leakage. Maximum 366 days, 2,000 rows, 512 KiB, 3 pending per requester, 50 pending globally, 10 requests per requester and 200 globally per rolling 24 hours. Quotas are provisional. Export contents expire one hour after request and metadata is eligible for cleanup seven days later; a separately scheduled maintenance worker clears contents and old metadata. Cancellation clears server content immediately after commit. Audit entries follow the separate reviewed audit retention policy; downloaded copies and backups are not remotely erased.

## Remaining gates

Approved privacy notice and data subject workflows, production worker scheduling and alarms, secret manager and key lifecycle (turn off requests and purge old jobs before rotation), encrypted database/backups and tested restore/deletion policy, hosting capacity and rate-limit review, cross-tenant/security/load verification and operational approval. No real database migration, live feature enablement or provider is implied.
