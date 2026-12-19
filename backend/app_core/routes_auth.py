"""Auth routes: POST /auth/login, GET /me, POST /auth/logout."""

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from slowapi import Limiter
from slowapi.util import get_remote_address

from .auth import clear_session_cookie, current_user, issue_access_token, provider, set_session_cookie
from .config import settings
from .storage import public_url
from .db import db
from .models import AccessOut, LoginIn, MeOut, Principal, Role, TokenOut
from .subscriptions import access

from .themes import resolve as resolve_theme

router = APIRouter()
BAD_LOGIN = "Incorrect email or mobile number, password, or restaurant code"
limiter = Limiter(key_func=get_remote_address)


async def _build_me(p: Principal) -> MeOut:
    tenant_slug = None
    tenant_name = None
    tenant_primary_color = None
    tenant_logo_url = None
    tenant_theme_preset = None
    tenant_font = None
    tenant_theme = None
    tenant_access = None
    if p.tenant_id:
        t = await db.tenants.find_one({"_id": p.tenant_id}, {"_id": 0})
        if t:
            tenant_slug = t.get("slug")
            tenant_name = t.get("name")
            tenant_primary_color = t.get("primary_color")
            tenant_logo_url = public_url(t.get("logo_key"))
            tenant_theme_preset = t.get("theme_preset")
            tenant_font = t.get("font", "system")
            tenant_theme = await resolve_theme({**t, "_id": p.tenant_id})
            tenant_access = AccessOut(**access(t))
    u = await db.users.find_one({"_id": p.user_id}, {"password_hash": 0})
    if not u:
        raise HTTPException(status_code=401, detail="User not found")
    return MeOut(
        id=p.user_id,
        tenant_id=p.tenant_id,
        tenant_slug=tenant_slug,
        tenant_name=tenant_name,
        tenant_primary_color=tenant_primary_color,
        tenant_logo_url=tenant_logo_url,
        tenant_theme_preset=tenant_theme_preset,
        tenant_font=tenant_font,
        tenant_theme=tenant_theme,
        tenant_access=tenant_access,
        email=u["email"],
        role=Role(u["role"]),
        name=u["name"],
        counter_ids=u.get("counter_ids", []),
        phone=u.get("phone"),
        must_change_password=bool(u.get("must_change_password")),
        csrf_token=p.csrf if p.via_cookie else None,
    )


@router.post("/auth/login", response_model=TokenOut)
@limiter.limit(settings.login_rate_limit)
async def login(request: Request, response: Response, body: LoginIn):
    # Resolve tenant_id from slug (tenant_slug omitted => platform super-admin login)
    tenant_id = None
    who = body.email.lower() if body.email else body.phone
    if body.tenant_slug:
        t = await db.tenants.find_one({"slug": body.tenant_slug}, {"_id": 1, "suspended": 1})
        if not t:
            # Audit without leaking tenant existence to client.
            await db.audit_logs.insert_one(
                {
                    "event": "login_failure",
                    "reason": "unknown_tenant",
                    "email": who,
                    "created_at": datetime.now(timezone.utc),
                    "ip": request.client.host if request.client else None,
                }
            )
            raise HTTPException(status_code=401, detail=BAD_LOGIN)
        if t.get("suspended"):
            raise HTTPException(status_code=403, detail="Tenant is suspended")
        tenant_id = t["_id"]

    p = await provider.authenticate(body.email, body.password, tenant_id, phone=body.phone)
    await db.audit_logs.insert_one(
        {
            "event": "login_success" if p else "login_failure",
            "email": who,
            "tenant_id": tenant_id,
            "created_at": datetime.now(timezone.utc),
            "ip": request.client.host if request.client else None,
        }
    )
    if not p:
        raise HTTPException(status_code=401, detail=BAD_LOGIN)
    return await session_out(p, body.mode, response)


async def session_out(p: Principal, mode: str, response: Response) -> TokenOut:
    """A new session for login, sign-up and set/change password."""
    token, expires_in, csrf = issue_access_token(p, mode)
    me = await _build_me(p)
    if mode == "cookie":
        # Web: the JWT only ever travels in the HttpOnly cookie; page scripts get just the CSRF secret.
        set_session_cookie(response, token, expires_in)
        me.csrf_token = csrf
        return TokenOut(access_token=None, token_type="cookie", expires_in=expires_in, csrf_token=csrf, user=me)
    return TokenOut(access_token=token, token_type="bearer", expires_in=expires_in, user=me)


@router.get("/me", response_model=MeOut)
async def me(p: Annotated[Principal, Depends(current_user)]):
    return await _build_me(p)


@router.post("/auth/logout")
async def logout(response: Response, p: Annotated[Principal, Depends(current_user)]):
    # Revoke this exact token server-side (cookie or bearer) and clear the web cookie.
    await db.revoked_tokens.update_one(
        {"_id": p.jti},
        {"$setOnInsert": {"user_id": p.user_id, "expires_at": datetime.fromtimestamp(p.exp, timezone.utc)}},
        upsert=True,
    )
    clear_session_cookie(response)
    await db.audit_logs.insert_one(
        {
            "event": "logout",
            "actor_id": p.user_id,
            "actor_email": p.email,
            "tenant_id": p.tenant_id,
            "created_at": datetime.now(timezone.utc),
        }
    )
    return {"ok": True}
