"""Public (customer) rate limits.

Diners share restaurant Wi-Fi (one public IP), so valid traffic is keyed by client IP + table token:
each table gets its own bucket. Failed QR lookups are limited strictly per IP, so guessing tokens is slow.
"""
from fastapi import HTTPException, Request
from limits import parse
from limits.storage import MemoryStorage
from limits.strategies import MovingWindowRateLimiter
from slowapi.util import get_remote_address

from .config import settings

_storage = MemoryStorage()  # in-memory like slowapi's; production: Redis (RELEASE_CHECKLIST, D-08)
_window = MovingWindowRateLimiter(_storage)
INVALID_LIMIT = parse(settings.invalid_token_rate_limit)


def ip_table_key(request: Request) -> str:
    return f"{get_remote_address(request)}|{request.query_params.get('t', '')[:64]}"


def check_invalid_budget(request: Request) -> None:
    """While an IP is over its failed-lookup budget, the lookup endpoint returns 429 for it."""
    if not _window.test(INVALID_LIMIT, get_remote_address(request)):
        raise HTTPException(status_code=429, detail="Too many attempts. Please wait a minute.")


def record_invalid(request: Request) -> None:
    _window.hit(INVALID_LIMIT, get_remote_address(request))


def reset() -> None:
    _storage.reset()
