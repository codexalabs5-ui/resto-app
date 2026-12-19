"""S2 one-time password links (USR-05).

invite: a new staff member or a restaurant owner added by the platform admin sets their first password (7 days).
reset:  "Forgot password" (emailed, 1 hour) or a reset link the owner/admin shares (24 hours).
The raw token is only in the link; the database keeps its SHA-256 hash. A link works once, and setting a password
signs out every older session (auth.current_user checks password_changed_at).
"""
import hashlib
import logging
import secrets
from datetime import timedelta
from typing import Literal, Optional

from .config import settings
from .email import get_email
from .models import AccessLinkOut, new_id, utcnow
from .repository import AccountRepo

log = logging.getLogger("restaurant-ecosystem.accounts")

INVITE_HOURS = 7 * 24
RESET_HOURS_SHARED = 24  # a link the owner/admin passes on (WhatsApp)
RESET_HOURS_EMAILED = 1  # "Forgot password": straight to the person's inbox


def token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def link_url(raw: str) -> str:
    return f"{settings.public_web_url}/set-password?t={raw}"


async def issue_link(user: dict, purpose: Literal["invite", "reset"], by: Optional[str], hours: int,
                     restaurant: Optional[dict] = None, email: bool = True) -> AccessLinkOut:
    raw = secrets.token_urlsafe(32)
    now = utcnow()
    expires = now + timedelta(hours=hours)
    await AccountRepo().add_token({"_id": new_id(), "user_id": user["_id"], "tenant_id": user.get("tenant_id"), "purpose": purpose,
                                   "token_hash": token_hash(raw), "created_by": by, "created_at": now, "expires_at": expires,
                                   "used_at": None})
    url = link_url(raw)
    emailed = False
    if email:
        where = f" for {restaurant['name']}" if restaurant else ""
        if purpose == "invite":
            subject = f"You're invited{where}"
            text = (f"Hello {user['name']},\n\nYou've been given an account{where}. Open this link to set your password "
                    f"(valid for {hours // 24} days):\n\n{url}\n")
        else:
            subject = "Reset your password"
            text = (f"Hello {user['name']},\n\nOpen this link to set a new password{where} (valid for "
                    f"{hours} {'hour' if hours == 1 else 'hours'}):\n\n{url}\n\nIf you didn't ask for this, ignore this email.")
        if restaurant:
            text += f"\nYour restaurant code is {restaurant['slug']}."
        try:
            await get_email().send(user["email"], subject, text)
            emailed = True
        except Exception:  # the link can still be shared by hand
            log.exception("password link email to user %s failed", user["_id"])
    return AccessLinkOut(url=url, purpose=purpose, expires_at=expires, emailed=emailed)
