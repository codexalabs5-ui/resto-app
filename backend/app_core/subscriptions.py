"""Restaurant plan and go-live rule (S1).

A restaurant takes customer (QR) orders only while it is LIVE:
  not suspended, AND its owner's email is verified (self sign-ups only), AND
  a free trial is running, OR a paid subscription is running, OR the platform admin gave it a free plan ("comp").
Staff can always sign in, so an owner whose trial ended can still see bills and renew.

plan: "trial" | "paid" | "comp" (free access, for good or until `comp_until`). Restaurants created before plans existed have no `plan` and count as "comp" (D-54).
"""
import math
from datetime import datetime, timedelta, timezone
from typing import Optional

from .config import settings
from .models import utcnow

TRIAL, PAID, COMP = "trial", "paid", "comp"


def new_trial(now: Optional[datetime] = None) -> dict:
    now = now or utcnow()
    return {"plan": TRIAL, "trial_ends_at": now + timedelta(days=settings.trial_days), "paid_until": None}


def _aware(d: Optional[datetime]) -> Optional[datetime]:
    return d.replace(tzinfo=timezone.utc) if d and d.tzinfo is None else d  # MongoDB returns naive UTC


def access(tenant: dict, now: Optional[datetime] = None) -> dict:
    """What the owner dashboard shows, and whether customers can order. `blockers` explains why not."""
    now = now or utcnow()
    plan = tenant.get("plan", COMP)
    trial_ends, paid_until = _aware(tenant.get("trial_ends_at")), _aware(tenant.get("paid_until"))
    comp_until = _aware(tenant.get("comp_until"))  # free access for a time; None = free for good
    email_ok = tenant.get("source") != "self_signup" or bool(tenant.get("email_verified"))
    running = (plan == COMP and (comp_until is None or now < comp_until)) or bool(trial_ends and now < trial_ends) or bool(paid_until and now < paid_until)
    blockers = []
    if tenant.get("suspended"):
        blockers.append("suspended")
    if not email_ok:
        blockers.append("email_unverified")
    if not running:
        blockers.append({TRIAL: "trial_ended", COMP: "free_access_ended"}.get(plan, "subscription_ended"))
    days_left = None
    end = {PAID: paid_until, TRIAL: trial_ends, COMP: comp_until}.get(plan)
    if end:
        days_left = max(0, math.ceil((end - now).total_seconds() / 86400))
    return {"plan": plan, "trial_ends_at": trial_ends, "paid_until": paid_until, "comp_until": comp_until, "days_left": days_left,
            "email_verified": email_ok, "live": not blockers, "blockers": blockers}


def is_live(tenant: dict) -> bool:
    return access(tenant)["live"]
