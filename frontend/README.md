# AMKA Finance — web companion MVP

AMKA is Asili Tech's cash-recording product for informal workers and small businesses. This responsive **demo** is a web companion to the existing WhatsApp-first backend in this repository. It does not connect to WhatsApp, a bank, a lender, a database or an AI service.

## Run
Requires Node.js 22.12+ (tested with Node 24).
```sh
npm ci
npm run test
npm run dev
npm run build
npm run preview
```
For a Vercel preview, use the Vite framework preset, the `frontend` root directory, `npm run build`, and output directory `dist`. No environment variables are needed.

## What's implemented
- Dashboard with income, expenses and net recorded movement in ZAR; today, rolling seven days, calendar month and all-time filters (Johannesburg date).
- Create, edit, delete, search and export records by type, category and income source.
- Daily cash activity and category breakdowns; basic bookkeeping explanations.
- Deterministic, limited text-to-entry parser with explicit review and save.
- Local storage persistence and reset. CSV export uses the current ledger filters and mitigates spreadsheet formula injection.

Use fictional entries only. Local storage is not encrypted, backed up or account-isolated; anyone with access to the browser might access it. The app starts with sample records and never sends entries to a server. Net recorded movement is not accounting profit, a bank balance, a verified financial report, or a credit score. The source selector uses sample source categories; it is not linked to real accounts.

## Production readiness gates
1. Restore or authorize the appropriate Asili Tech Supabase environment without changing unrelated projects or incurring charges. Create isolated AMKA schemas and implement user-scoped authorization and RLS; transactions must have owner IDs enforced by the server.
2. Add authentication, consent, data retention/deletion, server-side validation and integer-cent arithmetic.
3. Implement custom income sources, offline synchronization with conflict resolution and audit trails.
4. Connect the existing WhatsApp service only after validating message signatures, account ownership, consent, unique/idempotent message IDs and secure processing. Do not infer sensitive financial information from messages without user confirmation.
5. Pilot with consenting users; reconcile records and test recovery and accessibility before any real financial data is collected.

The web companion uses React and Vite. The Python WhatsApp backend remains at the repository root; this frontend is independent until secure integration is implemented. The previous implementation in the separate amka-finance repository is superseded.

The demo labels reflect AMKA 2.0's truth rules: pending form input is not a confirmed entry, summaries show their period/currency/recorded-data basis, and an empty period is unknown activity. The local edit/delete/reset workflows are not the immutable PostgreSQL ledger. A securely authenticated Next.js dashboard remains a later phase.
