# Phase 4 — synthetic fundraising preview

Implemented against the existing Phase 1 tables; no new dependencies or database migrations.
- Approved, published fictional projects can accept a synthetic contribution with an explicit test acknowledgment.
- Public receipt and reference lookup, pending/verified/failed statuses, and separate mock funding progress.
- Admin/finance reconciliation with simulated successful or failed provider confirmations. Row locks, unique references and atomic ledger transactions prevent duplicate settlement; immutable ledger and audit records.
- Live payments, fundraising and disbursements remain hard-disabled; real totals exclude all mock payments.
- Dealuxe Version 3 source contract documented in MOJAPOS_INTEGRATION.md; provider connections and actual WhatsApp receipt mapping are not yet tested or activated.

## VPS preview

Keep existing .env and HTTPS dev authentication. Add/update:
```dotenv
CONTRIBUTION_TEST_ENABLED=true
MOJAPOS_MOCK_MODE=true
PAYMENTS_ENABLED=false
FUNDRAISING_ENABLED=false
DISBURSEMENTS_ENABLED=false
```
Do not configure real keys. Restart gotalent.service only. Open a published fictional project, choose Simulate MTN MoMo contribution, enter a test amount and confirm. Copy the reference: status pending. Open Admin → Contributions & payment reconciliation and simulate success. Refresh receipt and project progress; test amount appears, real funding stays zero. Repeat with failed payment and confirm it is not credited. Verify reference via footer. Keep development basic authentication and synthetic-only data policy.
