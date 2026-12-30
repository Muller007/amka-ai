# ADR-0002: Blueprint-aligned modular monolith foundation

- Status: Proposed implementation baseline, pending product and security review
- Date: 2026-12-30
- Owner: AMKA product/engineering
- Context: The supplied AMKA 2.0 blueprint requires staged migration, correct financial records and secure defaults. Preserve accepted ADR-0001.
- Options: keep legacy Flask/in-memory runtime; introduce microservices; add isolated modular Python package. Choose the last with FastAPI for the new entrypoint, without changing the existing Flask sandbox.
- Decisions: PostgreSQL + SQLAlchemy/Alembic; Decimal/NUMERIC(19,4); UTC timestamps and explicit currency/timezone; candidate-only AI; membership-based authorization; transactionally persisted outbox. Separate identity and channel identifiers. Use one deployable backend, with future worker as another entrypoint. Defer Next.js dashboard until authenticated contract; preserve web demo only. No auto schema creation. No provider or vendor decision implied.
- Consequences: deterministic tests and database constraints before a live pilot; migrations reviewed and tested in ephemeral PostgreSQL. Legacy data and models are not migrated; the old tracked database remains in Git history even after untracking. Identity, messaging, AI and worker adapters need further security and operational testing.
- Security/privacy impact: fail closed if actor resolution is not configured, scope all business data, no financial content in logs, no real records in CI. Private export and consent/deletion policies pending legal review. Do not deploy legacy endpoints as new AMKA 2.0.
- Cost: no new managed services or charges; evaluate hosting and provider options before approval.
- Revisit: after pilot workload, provider, auth, residency, retention, SLO and backup decisions and risk review.
