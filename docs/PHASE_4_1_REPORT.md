# Phase 4.1 — contributor-led fundraising and MojaPOS sandbox integration

- Project listing and homepage now show the same test ledger total as the test project detail. Live balances are not inflated by test contributions.
- Applicants can create, edit and save private drafts without approved KYC. Submission, review approval and publication remain KYC-gated.
- Local mock contributions settle automatically according to the simulated outcome selected by the contributor; no admin action. Historical pending local mocks can be completed from their receipt. Admin finance monitoring is read-only.
- Opt-in MojaPOS sandbox transport: POST /payments/pay and GET /payments/status/{transactionId}, Bearer authentication, bounded reads, 8-second timeout, no redirects or automatic initiation retries. The gateway receives MTN phone digits as used by Dealuxe (26876xxxxxx or 26878xxxxxx); numbers are not stored in GoTalent.
- Gateway acceptance is not proof of settlement. Signed webhook and authenticated status lookup validate amount, currency, external reference, transaction ID, environment and terminal status. Pending intent is committed before the gateway request, and callback retries settle idempotently; uncertain initiation remains pending and is never automatically repeated.
- Local mock and actual sandbox use distinct provider namespaces, but both are isolated test ledger records. All real payment and disbursement functions remain disabled; no credentials copied. The public reference is GoTalent's UUID, not the gateway's WhatsApp receipt reference.
- No new dependencies or database migrations. Tests use synthetic gateway responses and do not call MTN/MojaPOS.

## VPS test deployment

Pull from development/phase-1, retain existing DB and secret, restart only gotalent.service. For local tests keep:
```dotenv
CONTRIBUTION_TEST_ENABLED=true
MOJAPOS_MOCK_MODE=true
MOJAPOS_SANDBOX_ENABLED=false
PAYMENTS_ENABLED=false
FUNDRAISING_ENABLED=false
DISBURSEMENTS_ENABLED=false
```

For actual provider testing, obtain **GoTalent-specific provider-authorized SANDBOX** credentials and test phone numbers. Do not mix in real merchant credentials or real wallet numbers. Replace existing keys rather than append duplicates:
```dotenv
CONTRIBUTION_TEST_ENABLED=true
MOJAPOS_MOCK_MODE=false
MOJAPOS_SANDBOX_ENABLED=true
MOJAPOS_EXPECTED_ENVIRONMENT=SANDBOX
MOJAPOS_API_URL=https://mojapos.com/api
MOJAPOS_API_KEY=<provider-issued sandbox key>
MOJAPOS_WEBHOOK_SECRET=<provider-issued sandbox signing secret>
MOJAPOS_VERIFY_WEBHOOK_SIGNATURE=true
PAYMENTS_ENABLED=false
FUNDRAISING_ENABLED=false
DISBURSEMENTS_ENABLED=false
```
Confirm with MojaPOS that these credentials and endpoint create only sandbox transactions. The alternate configured endpoint permitted by the transport is https://sandbox.mojapos.com/v1 if the provider confirms it. Confirmation of actual gateway behavior is outstanding. Keys must stay in the VPS .env (mode 600). Do not share them in chat or commit them.

Register https://gotalent.eswtn.com/payments/mojapos/webhook in the provider sandbox dashboard. Since the development preview is protected by nginx Basic Auth, add an exact-match location **inside the existing HTTPS server block**, with the same proxy headers as the existing application location:
```nginx
location = /payments/mojapos/webhook {
    auth_basic off;
    client_max_body_size 32k;
    proxy_pass http://127.0.0.1:5055;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
}
```
Keep all other preview pages protected. Run nginx -t before reload. An unsigned POST should return 403 when sandbox is enabled, 503 when disabled; it must never produce a ledger entry.
Restart only the GoTalent service after editing .env. Open a published fictional project and start a contribution using a provider-approved sandbox number; complete the provider test flow, wait for the receipt or press Check payment status. The list, homepage and detail must show the same test amount. A signed callback should update even without the contributor page open.

Operational limitations: no background poller, no automatic retry of uncertain initiations or automated refunds, no live payments, no WhatsApp sending or verified provider receipt mapping. If an initiation times out without a gateway ID, wait for signed callback or investigate using the reference; do not initiate again blindly. Actual sandbox testing must be performed on the VPS with authorized credentials. Do not publish real projects or accept real identity documents during preview.
