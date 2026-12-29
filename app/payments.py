"""MojaPOS contract from Dealuxe v3; Phase 4 contains no outbound HTTP path."""
import hashlib
import hmac
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

PAYMENT_INITIATE_ENDPOINT = "/payments/pay"
PAYMENT_STATUS_ENDPOINT = "/payments/status/{transaction_id}"
PROVIDER = "mojapos"
CURRENCY = "SZL"
SUCCESS = {"COMPLETED", "SUCCESS", "SUCCESSFUL"}
FAILURE = {"FAILED", "FAILURE", "DECLINED", "CANCELLED", "CANCELED"}


def money(value):
    if isinstance(value, bool):
        raise ValueError("Invalid amount")
    try:
        n = Decimal(str(value))
        if not n.is_finite() or not Decimal("0.01") <= n <= Decimal("100000.00") or n != n.quantize(Decimal("0.01")):
            raise ValueError("Invalid amount")
        return n.quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError):
        raise ValueError("Invalid amount") from None


def reference(value, maximum=150):
    if not isinstance(value, str) or len(value) > maximum or not re.fullmatch(r"[A-Za-z0-9_-]{8,150}", value):
        raise ValueError("Invalid reference")
    return value


def initiation_payload(*, amount, phone_number, external_id):
    """Pure contract builder, not a network call. Never log the payload."""
    reference(external_id, 64)
    if not isinstance(phone_number, str) or not re.fullmatch(r"\+268[0-9]{8}", phone_number):
        raise ValueError("Invalid mobile number")
    return {"provider": "MTN_MOMO", "amount": float(money(amount)), "currency": CURRENCY,
            "phoneNumber": phone_number,
            "metadata": {"externalId": external_id, "payerMessage": "GoTalent project contribution",
                         "payeeNote": "GoTalent contribution"}}


def verify_signature(raw_body, signature, secret):
    """Dealuxe's X-Platform-Signature contract, available for future integration."""
    match = re.fullmatch(r"sha256=([0-9a-fA-F]{64})", signature or "")
    if not secret or not secret.strip() or match is None:
        return False
    return hmac.compare_digest(hmac.digest(secret.encode("utf-8"), raw_body, hashlib.sha256),
                               bytes.fromhex(match.group(1)))


@dataclass(frozen=True)
class Confirmation:
    gateway_id: str
    external_id: str
    status: str
    amount: Decimal
    currency: str
    environment: str


def parse_callback(payload):
    """Validate the enveloped callback shape used by Dealuxe."""
    if not isinstance(payload, dict):
        raise ValueError("Invalid callback")
    reference(payload.get("id"))
    event = payload.get("event")
    if event not in ("payment.success", "payment.failed"):
        raise ValueError("Invalid event")
    environment = payload.get("environment")
    if environment not in ("SANDBOX", "LIVE"):
        raise ValueError("Invalid environment")
    data = payload.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("providerResponse"), dict):
        raise ValueError("Invalid callback data")
    provider = data["providerResponse"]
    allowed = SUCCESS if event == "payment.success" else FAILURE
    if data.get("status") not in allowed or ("status" in provider and provider["status"] not in allowed):
        raise ValueError("Status mismatch")
    amount = money(data.get("amount"))
    currency = data.get("currency")
    if currency != CURRENCY or ("currency" in provider and provider["currency"] != currency):
        raise ValueError("Currency mismatch")
    if "amount" in provider and money(provider["amount"]) != amount:
        raise ValueError("Amount mismatch")
    return Confirmation(reference(data.get("transactionId")), reference(provider.get("externalId"), 64),
                        "verified" if event == "payment.success" else "failed", amount, currency, environment)


def status_confirmation(record, expected_reference, expected_gateway):
    """Contract for authenticated status lookup; never treats PENDING as settlement."""
    if not isinstance(record, dict) or record.get("status") != "COMPLETED":
        raise ValueError("Payment not confirmed")
    provider = record.get("providerResponse") or {}
    if not isinstance(provider, dict):
        raise ValueError("Invalid status response")
    refs = [v for v in (record.get("reference"), provider.get("externalId")) if v not in (None, "")]
    if not refs or any(v != expected_reference for v in refs) or record.get("transactionId") != expected_gateway:
        raise ValueError("Reference mismatch")
    if record.get("currency") != CURRENCY or record.get("environment") not in ("SANDBOX", "LIVE"):
        raise ValueError("Invalid currency or environment")
    return Confirmation(reference(expected_gateway), reference(expected_reference, 64), "verified",
                        money(record.get("amount")), CURRENCY, record["environment"])


class MockProvider:
    """Synthetic gateway; request shape mirrors MojaPOS, but no phone is collected."""
    def initiate(self, *, reference):
        return {"transactionId": "mock_" + reference, "status": "PENDING"}

    def confirmation(self, *, reference, gateway_id, amount, success):
        status = "COMPLETED" if success else "FAILED"
        return parse_callback({"id": "testevent_" + gateway_id, "event": "payment.success" if success else "payment.failed",
            "environment": "SANDBOX", "data": {"transactionId": gateway_id, "status": status, "amount": str(amount),
                "currency": CURRENCY, "providerResponse": {"externalId": reference, "status": status}}})


class DisabledProvider:
    def initiate(self, **kwargs):
        raise RuntimeError("Live payments are disabled.")
    def verify(self, **kwargs):
        raise RuntimeError("Live verification is disabled.")
