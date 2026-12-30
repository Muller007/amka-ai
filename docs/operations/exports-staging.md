# Private report exports — staging

Only use a new isolated staging environment with synthetic records and approved signed-token identity. Default: `AMKA_ENABLE_EXPORTS=false`. Do not enable via the browser. Apply Alembic 0006 only to an approved database following backup and migration review. Set `AMKA_ENABLE_EXPORTS=true` and `AMKA_EXPORT_ENCRYPTION_KEY` (canonical unpadded base64url of 32 cryptographically random bytes) in the API and trusted worker secret manager; use the same dedicated secret in both, not the OIDC, cookie or webhook key. Never put it in Vercel browser variables or logs. Configure the same reviewed notice version in API and worker.

Run the worker from the private backend environment, for example once per minute with overlap protection and a runtime budget:
```sh
PYTHONPATH=src python -m amka.worker.exports --max-jobs 10
```
The worker uses skip-locked claims and atomic state updates, bounded data queries and expiry. Failed infrastructure transactions roll back and may be retried until expiry. Monitor aggregate pending age, terminal failure counts, worker errors and purge lag without logging payloads or identifiers. Match load limits to available database capacity before the pilot. For maintenance even with exports disabled:
```sh
PYTHONPATH=src python -m amka.worker.exports --purge-only
```
The purge operation clears expired contents and removes old terminal job metadata in bounded batches. Keep it scheduled during disablement. Database backups/WAL may still contain encrypted older data; establish backup retention and disposal independently, and do not promise deletion from backups or downloaded files. Key loss/rotation makes existing results unavailable; disable, expire/purge and verify before introducing a new key. Do not reuse a key for unrelated data.

API: `POST /api/v1/businesses/{id}/exports` with UUID Idempotency-Key, JSON ISO local start-inclusive/end-exclusive, returns 202 job metadata; GET list or /{job_id}; POST /{job_id}/cancel or /{job_id}/download. No payload in metadata or public links. Download responds with private non-cacheable CSV attachment only when ready, authorized and unexpired. Pending/expired/failed download rejected. New scope/notice requires a new job. Dashboard uses the same-origin API proxy and user-initiated download.

Verify using two distinct signed users and separate businesses: disabled flag, viewer/editor/outsider denial, retry/idempotency and quota, duplicate worker claims, corrected/voided/pending records excluded as applicable, precise totals and formula-neutralized descriptions, key tampering, consent withdrawal and re-acknowledgement, session revocation, cancellation, expiration/cleanup, backup restore and frontend behavior. Data-subject requests, deletion policy and formal pilot approval remain separate gates. Do not deploy or enable with real records until those reviews pass.
