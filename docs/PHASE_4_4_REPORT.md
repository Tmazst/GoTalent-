# Phase 4.4 — live gateway diagnostics and existing-payment recovery

An operator reported a persisted E1 LIVE intent with a placeholder init_ gateway reference and no MTN prompt. A separate unauthenticated GET to the initiation URL returned HTTP 404 with successful TCP/TLS timing. That proves connectivity for GET, not whether the original authenticated POST succeeded or failed. The earlier transport swallowed HTTP exceptions without retaining their status. The historical reason for that attempt cannot be reconstructed from current records.

Changes:
- The HTTP transport classifies HTTP failures, redirects, timeouts, DNS/TLS/connection failures, invalid JSON/response and size limits. No response body, headers, API key, secret or phone number are logged. No retries or redirects enabled.
- Live initiation logs the outbound attempt and persists a bounded diagnostic category and HTTP status if the outcome is uncertain; the private checkout displays it. The original slot remains reserved and is not reset.
- CLI can inspect the existing payment, optionally fetch the authenticated provider status by a real gateway transaction ID obtained from the merchant's dashboard, and apply only a matching terminal LIVE result. Does not send a POST or create a new contribution. Amount, currency, environment, both references and terminal status validated.
- Historical attempts will not gain diagnostics retroactively; no automatic recovery or new initiation is attempted. No schema changes or dependencies.

## VPS
```bash
cd /var/www/gotalent
runuser -u gotalent -- git pull --ff-only origin development/phase-1
systemctl restart gotalent.service
runuser -u gotalent -- .venv/bin/python -m flask --app wsgi live-payment-inspect
```
Keep live reconciliation enabled and switch live initiation off. Search the GoTalent MojaPOS dashboard for the original external reference and ask support for the POST status/error if it is not shown. If a valid gateway ID is found:
```bash
runuser -u gotalent -- .venv/bin/python -m flask --app wsgi live-payment-inspect --gateway-id YOUR_GATEWAY_TRANSACTION_ID
```
This is an authenticated GET without a ledger update. If it reports a matching terminal LIVE transaction, apply:
```bash
runuser -u gotalent -- .venv/bin/python -m flask --app wsgi live-payment-inspect --gateway-id YOUR_GATEWAY_TRANSACTION_ID --apply
```
If no transaction exists in the merchant dashboard, do not delete the slot or assume the request never reached the provider. Obtain explicit confirmation from the provider that the original reference did not create an outstanding payment before considering a separately authorized new test. No payments were sent during automated testing. Public payments remain disabled.
