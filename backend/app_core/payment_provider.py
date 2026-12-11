"""PaymentProvider interface (RULES.md #4) and MockUpiProvider, a simulated UPI gateway (no real gateway).

The mock keeps its own "gateway side" records in `mock_upi_gateway` (not tenant data: a real gateway would hold
these). Webhooks are signed with HMAC-SHA256 (Python's standard `hmac`) using MOCK_UPI_WEBHOOK_SECRET.
"""
import hashlib
import hmac
import json
import secrets
from abc import ABC, abstractmethod
from typing import Optional

from .config import settings
from .db import db
from .models import utcnow

SUCCEEDED, FAILED_EVENT = "payment.succeeded", "payment.failed"


class PaymentProvider(ABC):
    name: str

    @abstractmethod
    async def create_payment(self, merchant_ref: str, amount_paise: int, return_url: str) -> dict:
        """Returns {"provider_ref", "redirect_url"}."""

    @abstractmethod
    async def get_status(self, provider_ref: str) -> str:
        """CREATED | SUCCESS | FAILED | UNKNOWN (informational; only a verified webhook confirms a payment)."""

    @abstractmethod
    def verify_webhook(self, raw: bytes, signature: Optional[str]) -> dict:
        """Parsed event {event_id, type, provider_ref, amount_paise}. Raises ValueError on a bad signature."""

    @abstractmethod
    async def refund(self, provider_ref: str, amount_paise: int) -> str:
        """Returns the provider's refund reference."""


class MockUpiProvider(PaymentProvider):
    name = "mock_upi"

    def __init__(self, secret: str):
        self._secret = secret.encode()

    def sign(self, raw: bytes) -> str:
        return hmac.new(self._secret, raw, hashlib.sha256).hexdigest()

    async def create_payment(self, merchant_ref: str, amount_paise: int, return_url: str) -> dict:
        ref = f"mupi_{secrets.token_hex(12)}"
        await db.mock_upi_gateway.insert_one({"_id": ref, "merchant_ref": merchant_ref, "amount_paise": amount_paise,
                                              "return_url": return_url, "status": "CREATED", "created_at": utcnow()})
        return {"provider_ref": ref, "redirect_url": f"{settings.public_web_url}/api/dev/mock-upi/{ref}"}

    async def get_status(self, provider_ref: str) -> str:
        doc = await db.mock_upi_gateway.find_one({"_id": provider_ref})
        return doc["status"] if doc else "UNKNOWN"

    def verify_webhook(self, raw: bytes, signature: Optional[str]) -> dict:
        if not signature or not hmac.compare_digest(self.sign(raw), signature):
            raise ValueError("invalid signature")
        return json.loads(raw)

    async def refund(self, provider_ref: str, amount_paise: int) -> str:
        rid = f"mrf_{secrets.token_hex(8)}"
        await db.mock_upi_gateway.update_one({"_id": provider_ref}, {"$push": {"refunds": {"id": rid, "amount_paise": amount_paise, "at": utcnow()}}})
        return rid

    # ---- dev-only mock payment page (the "gateway side") ----
    async def gateway_payment(self, provider_ref: str) -> Optional[dict]:
        return await db.mock_upi_gateway.find_one({"_id": provider_ref})

    def event(self, provider_ref: str, kind: str, amount_paise: int) -> tuple[bytes, str]:
        raw = json.dumps({"event_id": f"evt_{secrets.token_hex(10)}", "type": kind, "provider_ref": provider_ref,
                          "amount_paise": amount_paise}).encode()
        return raw, self.sign(raw)

    async def simulate(self, provider_ref: str, action: str) -> list[tuple[bytes, str]]:
        """success | fail | abandon | duplicate (success webhook delivered twice) | wrong_amount. Returns webhooks to deliver."""
        doc = await self.gateway_payment(provider_ref)
        if not doc or action == "abandon":
            return []
        ok = action != "fail"
        await db.mock_upi_gateway.update_one({"_id": provider_ref}, {"$set": {"status": "SUCCESS" if ok else "FAILED"}})
        amount = doc["amount_paise"] + (100 if action == "wrong_amount" else 0)
        hook = self.event(provider_ref, SUCCEEDED if ok else FAILED_EVENT, amount)
        return [hook, hook] if action == "duplicate" else [hook]


_provider = MockUpiProvider(settings.mock_upi_webhook_secret)


def get_provider() -> MockUpiProvider:
    if settings.payment_provider != _provider.name:
        raise RuntimeError(f"Unknown PAYMENT_PROVIDER {settings.payment_provider!r}")
    return _provider
