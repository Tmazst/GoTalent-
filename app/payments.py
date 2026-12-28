"""Phase 1 contract: no payment provider may execute financial operations."""
from typing import Protocol

class PaymentProvider(Protocol):
    def initiate(self, *, project_id: int, amount, reference: str): ...
    def verify(self, *, reference: str): ...

class DisabledProvider:
    def initiate(self, **kwargs):
        raise RuntimeError("Payments are disabled in Phase 1.")
    def verify(self, **kwargs):
        raise RuntimeError("Payment verification is disabled in Phase 1.")
