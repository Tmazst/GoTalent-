# Phase 4.3 — project-led live payment acceptance test

Phase 4.2 deliberately restricted live initiation to the super administrator's admin page. This meant the project detail and listing did not show a real contribution button even if the live acceptance flags were set. Phase 4.3 makes the same one-time E1 live acceptance checkout accessible from the selected fictional project, including the public-style project listing and homepage when signed in as super administrator. It does not authorize contributors generally, change the one-time cap, or expose real test references to other users.

- When ready, the selected project's card/detail shows "Contribute E1 — live test". If locally blocked, it shows "Live checkout setup". If a payment was reserved, it shows "View live payment status".
- Project checkout: GET and POST /projects/<slug>/live-support, and POST /projects/<slug>/live-support/check. All three methods require super-admin role and the selected project (or the original reserved attempt). Existing admin routes still work. Both checkout paths share the same database-unique payment slot. No repeat payment on timeout.
- On the project page, the super administrator can see the verified real acceptance-test amount separately from donation progress. Guests and applicants cannot see the pilot button, payment references, or test ledger amount.
- The private checkout and CLI display a local readiness checklist. They check flags, API URL, presence of credentials, signature verification, approved published fictional project, MTN number format and unused payment slot. No gateway call is made for readiness.
- No public live donations or withdrawals. Mock and sandbox totals stay separate. No new dependencies or migrations.

## Deploy and diagnose

```bash
cd /var/www/gotalent
runuser -u gotalent -- git pull --ff-only origin development/phase-1
systemctl restart gotalent.service
runuser -u gotalent -- .venv/bin/python -m flask --app wsgi live-payment-readiness
```

The output contains no API key, signing secret, or phone number. If a check is BLOCKED, fix the corresponding flag/setting in .env (one occurrence each) and restart. If the one-time slot is already reserved, open the receipt rather than resetting it; a previous request may already have reached MojaPOS. The CLI checks the app configuration as loaded by the CLI, not any extra environment variables injected exclusively by systemd.

See [Phase 4.2 guide](PHASE_4_2_REPORT.md) for the dedicated merchant settings, exact Nginx webhook exemption and callback URL. An unsigned callback POST should return 403 when live reconciliation is enabled; this confirms routing and local rejection only, not signature compatibility or gateway delivery.

Sign in as the actual GoTalent super administrator (not merely the Nginx preview user), open the configured project and choose the live checkout button. Confirm the masked number and exactly E1.00 prior to sending, approve on your own phone and check the authenticated receipt. Compare the provider response reference (if supplied) with the WhatsApp notification. If uncertain, do not retry the payment. After the attempt disable MOJAPOS_LIVE_TEST_ENABLED but leave reconciliation enabled.

All automated tests use mocked gateway responses. The actual live transaction has not been executed. Contributor accounts, guest live donations and real fundraising activation are future work; the purpose of this phase is to validate one real checkout safely.
