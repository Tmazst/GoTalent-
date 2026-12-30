# Phase 4.2 — controlled live acceptance test

The dedicated GoTalent MojaPOS project is expected to have its own LIVE key and webhook signing secret. Confirm those credentials and the E1 minimum with MojaPOS before requesting payment. No provider request has been made by our automated tests.

This phase allows exactly **one E1.00 real payment attempt** in the database, initiated by a signed-in super administrator only. It must target a designated published fictional project and a server-configured MTN number owned by the operator. Confirmation of an actual debit is performed by the provider, never by an administrator. A database-unique acceptance-test slot is committed before the gateway POST; replay, restart, failed responses and uncertain timeouts cannot trigger another charge via this flow. No reset route is exposed.

The real acceptance-test ledger entry is marked is_mock=false and entry_type=live_test_contribution, with distinct gateway provider namespace. It is intentionally excluded from public donations and project spendable balances. The private test screen shows the GoTalent reference, gateway transaction ID, optional providerReference if returned and validated, and actual test ledger amount. ProviderReference is not assumed to be the WhatsApp receipt reference; compare the two manually. No phone number, key, webhook secret or full gateway request is stored or logged by this workflow. The masked last four digits are displayed for confirmation.

Only signed LIVE webhook confirmations or authenticated status lookup matching the stored currency, amount, reference, gateway ID and LIVE environment can settle the entry. Reconciliation remains available when new test initiation is disabled. Local/mock and sandbox payment routes cannot credit this ledger. Public live fundraising and disbursements remain disabled. No automatic refunds, retry, payout or general live checkout is implemented.

## Deploy
Pull development/phase-1 on the VPS and restart after setting the existing .env values (one occurrence each). No new packages or migrations.

Before enabling initiation, keep the site HTTPS and Basic Auth protected, and ensure the following exact webhook location is INSIDE the existing HTTPS server block in its Nginx config:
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
If already configured, do not duplicate it. Run nginx -t && systemctl reload nginx. Register the URL https://gotalent.eswtn.com/payments/mojapos/webhook in the GoTalent project in MojaPOS.

Set the following; retain your existing live API key and signing secret securely in .env mode 600:
```dotenv
PAYMENTS_ENABLED=false
FUNDRAISING_ENABLED=false
DISBURSEMENTS_ENABLED=false
CONTRIBUTION_TEST_ENABLED=false
MOJAPOS_MOCK_MODE=false
MOJAPOS_SANDBOX_ENABLED=false
MOJAPOS_EXPECTED_ENVIRONMENT=LIVE
MOJAPOS_VERIFY_WEBHOOK_SIGNATURE=true
MOJAPOS_API_URL=https://mojapos.com/api
MOJAPOS_LIVE_TEST_RECONCILIATION_ENABLED=true
MOJAPOS_LIVE_TEST_ENABLED=false
MOJAPOS_LIVE_TEST_PROJECT_SLUG=<published fictional project slug>
MOJAPOS_LIVE_TEST_PHONE=<own MTN number with +268>
```
Restart GoTalent. An unsigned POST to https://gotalent.eswtn.com/payments/mojapos/webhook must return 403, not 401, 200 or 503. Check the merchant project and amount with MojaPOS. Only then change MOJAPOS_LIVE_TEST_ENABLED=true and restart. Sign in as super administrator; go to /admin/live-payment-test. Check the project and masked phone number, type REAL E1, request payment and approve it on your own MTN MoMo device. No PIN should be entered on GoTalent. A verified payment should show a dedicated E1.00 real acceptance-test ledger. On mismatch or uncertainty, stop and investigate with MojaPOS rather than sending another payment. Compare WhatsApp receipt reference with the gateway response reference, if present.

After the attempt, set MOJAPOS_LIVE_TEST_ENABLED=false and restart. Keep LIVE reconciliation enabled, so late signed callbacks or authenticated status checks can resolve an outstanding payment. Do not delete the slot, change keys mid-flight, disburse, or credit fictional beneficiaries. Arrange return/reconciliation of the test funds with the merchant, if needed. No live gateway transaction was performed by automated tests; an actual VPS test is still required.
