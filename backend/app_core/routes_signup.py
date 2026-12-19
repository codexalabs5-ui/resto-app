"""S1 restaurant self sign-up: POST /auth/signup, email verification, GET /onboarding (setup checklist).

A restaurant owner signs up with restaurant name, own name, email, phone, city and password. That creates the
restaurant (on a free trial) and its owner, and signs the owner in. Customers can order once the owner's email is
verified and while the trial or a subscription runs (subscriptions.py). One free trial per email and per phone.
"""
import hashlib
import hmac
import logging
import re
import secrets
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pymongo.errors import DuplicateKeyError

from .auth import hash_password, issue_access_token, provider, require_roles, set_session_cookie
from .config import settings
from .email import get_email
from .models import (AccessOut, OnboardingOut, OnboardingStep, PaymentMode, Principal, Role, SignupIn, TokenOut,
                     VerifyEmailIn, new_id, utcnow)
from .repository import SignupRepo, TenantRepo
from .routes_auth import _build_me, limiter
from .subscriptions import access, new_trial

router = APIRouter()
log = logging.getLogger("restaurant-ecosystem.signup")

CODE_MINUTES = 15
MAX_WRONG_CODES = 5
RESEND_GAP_SECONDS = 60
MAX_CODES_PER_HOUR = 5


def slug_base(name: str) -> str:
    """'See & Eats Café' -> 'see-eats-caf'. The restaurant code customers see in QR links and staff type at sign-in."""
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:50].strip("-")
    return s if len(s) >= 2 else "restaurant"


def candidate_slugs(name: str, city: str) -> list[str]:
    base = slug_base(name)
    with_city = f"{base}-{slug_base(city)}"[:60].strip("-")
    return [base, with_city] + [f"{base}-{n}" for n in range(2, 30)]


def _code_hash(code: str) -> str:
    return hmac.new(settings.jwt_secret.encode(), code.encode(), hashlib.sha256).hexdigest()


async def _send_code(repo: SignupRepo, user: dict, tenant: dict) -> None:
    code = f"{secrets.randbelow(10**6):06d}"
    now = utcnow()
    await repo.add_code({"_id": new_id(), "user_id": user["_id"], "tenant_id": tenant["_id"], "code_hash": _code_hash(code),
                         "attempts": 0, "created_at": now, "expires_at": now + timedelta(minutes=CODE_MINUTES)})
    text = (f"Hello {user['name']},\n\nYour verification code is {code}. It expires in {CODE_MINUTES} minutes.\n\n"
            f"Your restaurant code is {tenant['slug']}. Use it with your email and password to sign in.\n\n"
            "If you didn't sign up, you can ignore this email.")
    try:
        await get_email().send(user["email"], f"{code} is your verification code", text)
    except Exception:  # sign-up still succeeds; the owner can press "Send a new code"
        log.exception("verification email to user %s failed", user["_id"])


@router.post("/auth/signup", response_model=TokenOut, status_code=201)
@limiter.limit(settings.signup_rate_limit)
async def signup(request: Request, response: Response, body: SignupIn):
    repo = SignupRepo()
    email_lower = body.email.strip().lower()
    taken = await repo.signup_owner_exists(email_lower, body.phone)
    if taken:
        what = "email" if taken == "email" else "phone number"
        raise HTTPException(status_code=409, detail=f"This {what} already has a restaurant. Please sign in instead.")
    now = utcnow()
    tenant = {"name": body.restaurant_name, "vertical": "restaurant", "city": body.city,
              # pay-later until the restaurant connects its own payment gateway (step D)
              "payment_mode": PaymentMode.PAY_LATER_ONLY.value, "logo_url": None, "theme_preset": "terracotta",
              "primary_color": "#D35400", "suspended": False, "created_at": now,
              "source": "self_signup", "email_verified": False, **new_trial(now)}
    for slug in candidate_slugs(body.restaurant_name, body.city):
        tenant.update(_id=new_id(), slug=slug)
        try:
            await repo.insert_tenant(tenant)
            break
        except DuplicateKeyError:
            continue
    else:
        raise HTTPException(status_code=409, detail="Couldn't create a restaurant code for this name. Please add the area to the name.")
    owner = {"_id": new_id(), "email": body.email, "email_lower": email_lower, "phone": body.phone,
             "password_hash": hash_password(body.password), "role": Role.OWNER.value, "name": body.owner_name,
             "counter_ids": [], "disabled": False, "self_signup": True, "email_verified": False, "created_at": now}
    try:
        await repo.insert_owner(tenant["_id"], owner)
    except DuplicateKeyError:  # the same email / phone signing up twice at the same moment
        await repo.delete_new_tenant(tenant["_id"])
        raise HTTPException(status_code=409, detail="This email or phone number already has a restaurant. Please sign in instead.")
    # A first counter, so menu items can be added straight away (renamed or added to from Settings).
    await repo.insert_counter(tenant["_id"], {"_id": new_id(), "name": "Kitchen", "name_lower": "kitchen", "active": True,
                                              "created_at": now})
    owner["tenant_id"] = tenant["_id"]
    await TenantRepo.for_customer(tenant["_id"]).audit("tenant_signed_up", {"slug": tenant["slug"], "owner_email": body.email,
                                                                             "ip": request.client.host if request.client else None})
    await _send_code(repo, owner, tenant)

    p = await provider.authenticate(body.email, body.password, tenant["_id"])
    token, expires_in, csrf = issue_access_token(p, body.mode)
    me = await _build_me(p)
    if body.mode == "cookie":
        set_session_cookie(response, token, expires_in)
        me.csrf_token = csrf
        return TokenOut(access_token=None, token_type="cookie", expires_in=expires_in, csrf_token=csrf, user=me)
    return TokenOut(access_token=token, token_type="bearer", expires_in=expires_in, user=me)


async def _unverified_owner(p: Principal) -> tuple[SignupRepo, dict, dict]:
    repo = SignupRepo()
    user, tenant = await repo.get_user(p.user_id), await repo.get_tenant(p.tenant_id)
    if not user or not user.get("self_signup"):
        raise HTTPException(status_code=404, detail="Nothing to verify for this account.")
    if user.get("email_verified"):
        raise HTTPException(status_code=409, detail="Your email is already verified.")
    return repo, user, tenant


@router.post("/auth/verify-email", response_model=AccessOut)
async def verify_email(body: VerifyEmailIn, p: Annotated[Principal, Depends(require_roles(Role.OWNER))]):
    repo, user, tenant = await _unverified_owner(p)
    c = await repo.latest_code(user["_id"])
    if not c or c["expires_at"].replace(tzinfo=None) < utcnow().replace(tzinfo=None):
        raise HTTPException(status_code=410, detail="This code has expired. Send a new code.")
    if c["attempts"] >= MAX_WRONG_CODES:
        raise HTTPException(status_code=429, detail="Too many wrong codes. Send a new code.")
    if not hmac.compare_digest(c["code_hash"], _code_hash(body.code)):
        await repo.count_wrong_attempt(c["_id"])
        raise HTTPException(status_code=422, detail="That code isn't right. Check the email and try again.")
    await repo.mark_email_verified(user["_id"], tenant["_id"])
    await TenantRepo(p).audit("email_verified", {"user_id": user["_id"]})
    return AccessOut(**access(await repo.get_tenant(tenant["_id"])))


@router.post("/auth/verify-email/resend")
async def resend_code(p: Annotated[Principal, Depends(require_roles(Role.OWNER))]):
    repo, user, tenant = await _unverified_owner(p)
    now = utcnow()
    last = await repo.latest_code(user["_id"])
    if last and (now.replace(tzinfo=None) - last["created_at"].replace(tzinfo=None)).total_seconds() < RESEND_GAP_SECONDS:
        raise HTTPException(status_code=429, detail="Please wait a minute before asking for another code.")
    if await repo.codes_since(user["_id"], now - timedelta(hours=1)) >= MAX_CODES_PER_HOUR:
        raise HTTPException(status_code=429, detail="Too many codes sent. Please try again in an hour.")
    await _send_code(repo, user, tenant)
    return {"ok": True, "sent_to": user["email"]}


@router.get("/onboarding", response_model=OnboardingOut)
async def onboarding(p: Annotated[Principal, Depends(require_roles(Role.OWNER, Role.ADMIN))]):
    """Setup checklist for a new restaurant, worked out from its data (nothing to tick by hand)."""
    repo = TenantRepo(p)
    t = await repo.get_tenant()
    a = access(t)
    steps = []
    if t.get("source") == "self_signup":
        steps.append(OnboardingStep(key="verify_email", label="Verify your email", done=a["email_verified"]))
    steps += [
        OnboardingStep(key="menu", label="Add your menu", done=await repo.count("menu_items", {}) > 0),
        OnboardingStep(key="tables", label="Add tables and print their QR codes", done=await repo.count("tables", {}) > 0),
        OnboardingStep(key="test_order", label="Scan a QR code and place a test order", done=await repo.count("orders", {}) > 0),
        OnboardingStep(key="staff", label="Add your staff", done=len(await repo.list_users()) > 1, optional=True),
        OnboardingStep(key="branding", label="Add your logo and colours", done=bool(t.get("logo_key")), optional=True),
    ]
    return OnboardingOut(access=AccessOut(**a), steps=steps, complete=all(s.done for s in steps if not s.optional))
