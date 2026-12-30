# MojaPOS integration — source contract (Phase 4)

**Updated in Phase 4.1:** see [the integration and deployment guide](PHASE_4_1_REPORT.md). A gated sandbox HTTP transport, signed webhook and automatic contributor-led settlement are now implemented; the following is the historical Phase 4 contract review.

Reviewed existing repository [Dealuxe Version 3 payment service](https://github.com/Tmazst/Dealuxe/blob/codex/version-3-upgrade/services/payment_service.py),
[reconciliation](https://github.com/Tmazst/Dealuxe/blob/codex/version-3-upgrade/services/payment_reconciliation.py) and
[configuration](https://github.com/Tmazst/Dealuxe/blob/codex/version-3-upgrade/config.py).
This is source-level verification, not a review of the production server's configuration or a gateway transaction.

## Confirmed source contract

- Initiate: POST `https://mojapos.com/api/payments/pay`, JSON, `Authorization: Bearer <MOJAPOS_API_KEY>`.
- Payload: `provider: MTN_MOMO`, amount, `currency: SZL`, `phoneNumber`, metadata containing unique `externalId`, `payerMessage`, `payeeNote`.
- Accepted response includes `transactionId`, optional `providerReference` and status. Acceptance is not payment confirmation.
- Check status via GET `{MOJAPOS_API_URL}/payments/status/{transactionId}`. Completed status needs matching gateway ID, external reference, amount, environment and currency.
- Callback uses `X-Platform-Signature: sha256=<HMAC-SHA256 raw body>` and the webhook secret. Events `payment.success` and `payment.failed`, envelope environment, data.transactionId, data.amount, data.currency, data.status, data.providerResponse.externalId. Verify signature before decoding; match all identifiers, state and amount prior to settling. No callback route is exposed in Phase 4.
- Config names retained in .env.example: MOJAPOS_API_URL, MOJAPOS_API_KEY, MOJAPOS_WEBHOOK_SECRET, MOJAPOS_VERIFY_WEBHOOK_SIGNATURE, MOJAPOS_EXPECTED_ENVIRONMENT, MOJAPOS_EXPECTED_CURRENCY, MOJAPOS_WEBHOOK_RECONCILIATION_MODE, MOJAPOS_WEBHOOK_MAX_BYTES, MOJAPOS_CALLBACK_URL. These are **reserved** except for MOJAPOS_MOCK_MODE; no live settings or secrets are loaded by the current payment module. Dealuxe also declares merchant ID and secret key, but its initiation request uses bearer authentication, not those fields.

## GoTalent distinction

Phase 4 implements a synthetic provider, contract builders/parsers, signed form nonce and transactional reconciliation. It never makes HTTP requests, accepts gateway callbacks, collects phone numbers, moves real money or sends WhatsApp messages. Simulated test IDs and the public GoTalent UUID are separate. No Dealuxe credentials copied. Public reference lookup does not expose private provider IDs or donor details. Only verified synthetic contributions enter the mock ledger; real totals exclude them. Reconciliation is limited to admins and finance staff. A terminal result is idempotent and cannot be reversed by a conflicting result.

Before enabling a real or provider-sandbox integration: obtain GoTalent-specific merchant/API and webhook credentials, verify provider phone formatting and captured responses, confirm providerReference versus the WhatsApp receipt reference with actual sample messages (redact PII), callback routing/authentication, settlement/custody, fees, refunds/reversals and reconciliation. Test end-to-end with a provider-authorized sandbox, then review and authorize activation separately. Do not copy Dealuxe's production .env or reuse its merchant credentials automatically.
