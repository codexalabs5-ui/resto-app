"""Outgoing email through the EmailProvider interface (like PaymentProvider / StorageProvider).

"console" (development) prints the message to the backend log and keeps it in memory for tests; nothing is sent.
"resend" sends through resend.com (free tier: 3,000 emails a month), which needs a verified sending domain.
"""
import logging
from abc import ABC, abstractmethod
from functools import lru_cache

import httpx

from .config import settings

log = logging.getLogger("restaurant-ecosystem.email")


class EmailProvider(ABC):
    name: str

    @abstractmethod
    async def send(self, to: str, subject: str, text: str) -> None:
        """Sends a plain-text email. Raises on failure."""


class ConsoleEmailProvider(EmailProvider):
    name = "console"

    def __init__(self) -> None:
        self.outbox: list[dict] = []  # tests read the messages from here

    async def send(self, to: str, subject: str, text: str) -> None:
        self.outbox.append({"to": to, "subject": subject, "text": text})
        log.info("EMAIL (console, not sent) to=%s subject=%s\n%s", to, subject, text)


class ResendEmailProvider(EmailProvider):
    name = "resend"
    URL = "https://api.resend.com/emails"

    def __init__(self, api_key: str, sender: str) -> None:
        self._key, self._from = api_key, sender

    async def send(self, to: str, subject: str, text: str) -> None:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(self.URL, headers={"Authorization": f"Bearer {self._key}"},
                                  json={"from": self._from, "to": [to], "subject": subject, "text": text})
        r.raise_for_status()


@lru_cache
def get_email() -> EmailProvider:
    if settings.email_provider == "console":
        return ConsoleEmailProvider()
    if settings.email_provider == "resend":
        return ResendEmailProvider(settings.resend_api_key, settings.email_from)
    raise RuntimeError(f"Unknown EMAIL_PROVIDER {settings.email_provider!r}")
