"""MojaPOS contract from Dealuxe v3; Phase 4.2 adds a separate, restricted live acceptance test."""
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
    if not isinstance(phone_number, str) or not re.fullmatch(r"\+?268(?:76|78)[0-9]{6}", phone_number):
        raise ValueError("Invalid mobile number")
    return {"provider": "MTN_MOMO", "amount": float(money(amount)), "currency": CURRENCY,
            "phoneNumber": phone_number.lstrip("+"),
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
    if not isinstance(data.get("status"), str) or data["status"] not in allowed or ("status" in provider and (not isinstance(provider["status"], str) or provider["status"] not in allowed)):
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
    if not isinstance(record, dict) or not isinstance(record.get("status"),str):
        raise ValueError("Payment not confirmed")
    status=record["status"]
    if status != "COMPLETED" and status not in FAILURE:
        raise ValueError("Payment not confirmed")
    provider = record.get("providerResponse") or {}
    if not isinstance(provider, dict):
        raise ValueError("Invalid status response")
    refs = [v for v in (record.get("reference"), provider.get("externalId")) if v not in (None, "")]
    if not refs or any(v != expected_reference for v in refs) or record.get("transactionId") != expected_gateway:
        raise ValueError("Reference mismatch")
    if record.get("currency") != CURRENCY or record.get("environment") not in ("SANDBOX", "LIVE"):
        raise ValueError("Invalid currency or environment")
    amount=money(record.get("amount"))
    if ("amount" in provider and money(provider["amount"])!=amount) or ("currency" in provider and provider["currency"]!=CURRENCY):
        raise ValueError("Provider amount or currency mismatch")
    if "status" in provider and (not isinstance(provider["status"],str) or provider["status"] not in (SUCCESS if status=="COMPLETED" else FAILURE)):
        raise ValueError("Provider status mismatch")
    return Confirmation(reference(expected_gateway), reference(expected_reference, 64),
                        "verified" if status=="COMPLETED" else "failed", amount, CURRENCY, record["environment"])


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

# Distinct provider namespaces ensure a synthetic payment cannot be reconciled
# through the real sandbox callback (and vice versa).
SANDBOX_PROVIDER = "mojapos_sandbox"
ALLOWED_API_BASES = {"https://mojapos.com/api", "https://sandbox.mojapos.com/v1"}

class GatewayUnavailable(RuntimeError):
    """Unknown outcome; only bounded diagnostic metadata is safe to retain."""
    def __init__(self, message="Gateway outcome unknown", *, category="unknown", http_status=None):
        super().__init__(message)
        self.category = category if category in {
            "http_error", "redirect", "timeout", "dns", "tls", "connection",
            "invalid_json", "invalid_response", "response_too_large", "unknown"
        } else "unknown"
        self.http_status = http_status if type(http_status) is int and 100 <= http_status <= 599 else None

    def diagnostic(self):
        return {"category": self.category, "http_status": self.http_status}



class SandboxProvider:
    """Authenticated MojaPOS HTTP transport. Only configured sandbox credentials."""
    def __init__(self, config):
        if (not config.get("MOJAPOS_SANDBOX_ENABLED") or config.get("MOJAPOS_MOCK_MODE")
                or config.get("MOJAPOS_EXPECTED_ENVIRONMENT") != "SANDBOX"
                or not config.get("MOJAPOS_VERIFY_WEBHOOK_SIGNATURE")
                or not str(config.get("MOJAPOS_WEBHOOK_SECRET") or "").strip()
                or not str(config.get("MOJAPOS_API_KEY") or "").strip()
                or config.get("MOJAPOS_API_URL", "").rstrip("/") not in ALLOWED_API_BASES):
            raise GatewayUnavailable("Sandbox configuration is incomplete")
        self.base = config["MOJAPOS_API_URL"].rstrip("/")
        self.key = config["MOJAPOS_API_KEY"]

    def _request(self, method, path, payload=None):
        import json
        import socket
        import ssl
        from urllib.request import Request, build_opener, HTTPRedirectHandler
        from urllib.error import URLError, HTTPError
        from http.client import HTTPException
        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        req = Request(self.base + path, method=method,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"Authorization": "Bearer " + self.key, "Content-Type":"application/json", "Accept":"application/json"})
        http_status=None
        self.last_http_status=None
        try:
            with build_opener(NoRedirect()).open(req, timeout=8) as response:
                http_status=getattr(response,"status",200)
                self.last_http_status=http_status
                raw = response.read(65537)
                if len(raw)>65536:
                    raise GatewayUnavailable("Response too large",category="response_too_large",http_status=http_status)
                try:
                    result=json.loads(raw)
                except (ValueError,UnicodeError):
                    raise GatewayUnavailable("Invalid gateway JSON",category="invalid_json",http_status=http_status) from None
                if not isinstance(result, dict):
                    raise GatewayUnavailable("Invalid gateway response",category="invalid_response",http_status=http_status)
                return result
        except HTTPError as exc:
            code=exc.code
            exc.close()
            raise GatewayUnavailable("Gateway HTTP error", category="redirect" if 300<=code<400 else "http_error",http_status=code) from None
        except (URLError, OSError, HTTPException) as exc:
            reason=exc.reason if isinstance(exc,URLError) else exc
            category=("timeout" if isinstance(reason,(TimeoutError,socket.timeout)) else
                      "dns" if isinstance(reason,socket.gaierror) else
                      "tls" if isinstance(reason,ssl.SSLError) else "connection")
            raise GatewayUnavailable("Gateway connection unavailable",category=category,http_status=http_status) from None
        except ValueError:
            raise GatewayUnavailable("Invalid gateway response",category="invalid_response",http_status=http_status) from None

    def initiate(self, *, amount, phone_number, external_id):
        return self._request("POST", PAYMENT_INITIATE_ENDPOINT,
                             initiation_payload(amount=amount, phone_number=phone_number, external_id=external_id))

    def status(self, gateway_id):
        return self._request("GET", PAYMENT_STATUS_ENDPOINT.format(transaction_id=reference(gateway_id)))

LIVE_TEST_PROVIDER = "mojapos_live_test"
LIVE_TEST_AMOUNT = Decimal("1.00")


class LiveTestProvider(SandboxProvider):
    """Same authenticated transport, explicit live-only gates and fixed test amount."""
    def __init__(self, config):
        if (not config.get("MOJAPOS_LIVE_TEST_RECONCILIATION_ENABLED")
                or config.get("MOJAPOS_SANDBOX_ENABLED") or config.get("MOJAPOS_MOCK_MODE")
                or config.get("MOJAPOS_EXPECTED_ENVIRONMENT") != "LIVE"
                or not config.get("MOJAPOS_VERIFY_WEBHOOK_SIGNATURE")
                or not str(config.get("MOJAPOS_API_KEY") or "").strip()
                or not str(config.get("MOJAPOS_WEBHOOK_SECRET") or "").strip()
                or config.get("MOJAPOS_API_URL", "").rstrip("/") != "https://mojapos.com/api"):
            raise GatewayUnavailable("Live test reconciliation is not configured")
        self.base = "https://mojapos.com/api"
        self.key = config["MOJAPOS_API_KEY"]
        self.can_initiate = bool(config.get("MOJAPOS_LIVE_TEST_ENABLED"))
        self.phone = str(config.get("MOJAPOS_LIVE_TEST_PHONE") or "").strip().replace(" ", "")

    def initiate(self, *, amount, phone_number, external_id):
        if not self.can_initiate or money(amount) != LIVE_TEST_AMOUNT or phone_number != self.phone:
            raise GatewayUnavailable("Live test initiation not authorized")
        return super().initiate(amount=amount, phone_number=phone_number, external_id=external_id)
