"""S2 accounts (USR-03/05): one-time password links, forgot / change password, and links the owner or admin
shares with staff (WhatsApp or copy). Opening a link and setting a password also signs the person in.
"""
from datetime import timezone
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel

from .accounts import INVITE_HOURS, RESET_HOURS_EMAILED, RESET_HOURS_SHARED, issue_link, token_hash
from .auth import current_user, hash_password, require_roles, verify_password
from .config import settings
from .models import (AccessLinkOut, ChangePasswordIn, ForgotPasswordIn, Principal, Role, SetPasswordIn, TokenOut, utcnow)
from .repository import AccountRepo, TenantRepo
from .routes_auth import limiter, session_out

router = APIRouter()
GONE = "This link has expired or was already used. Ask for a new one."


class LinkInfoOut(BaseModel):
    purpose: str
    name: str
    email: str
    restaurant_name: Optional[str] = None
    restaurant_code: Optional[str] = None


async def _live_token(raw: str) -> tuple[AccountRepo, dict, dict]:
    repo = AccountRepo()
    tok = await repo.token(token_hash(raw))
    if not tok:
        raise HTTPException(status_code=404, detail="This link isn't valid. Check you copied all of it.")
    expires = tok["expires_at"].replace(tzinfo=tok["expires_at"].tzinfo or timezone.utc)
    user = await repo.get_user(tok["user_id"])
    if tok.get("used_at") or expires <= utcnow() or not user or user.get("disabled"):
        raise HTTPException(status_code=410, detail=GONE)
    t = await repo.tenant(user.get("tenant_id"))
    if user.get("tenant_id") and (not t or t.get("suspended")):
        raise HTTPException(status_code=410, detail=GONE)
    return repo, tok, user


@router.get("/auth/password-link", response_model=LinkInfoOut)
@limiter.limit(settings.login_rate_limit)
async def link_info(request: Request, t: Annotated[str, Query(min_length=20, max_length=200)]):
    """What the set-password page shows before the person types a password."""
    repo, tok, user = await _live_token(t)
    rest = await repo.tenant(user.get("tenant_id"))
    return LinkInfoOut(purpose=tok["purpose"], name=user["name"], email=user["email"],
                       restaurant_name=rest and rest["name"], restaurant_code=rest and rest["slug"])


@router.post("/auth/set-password", response_model=TokenOut)
@limiter.limit(settings.login_rate_limit)
async def set_password(request: Request, response: Response, body: SetPasswordIn):
    repo, tok, user = await _live_token(body.token)
    if not await repo.use_token(tok["_id"]):
        raise HTTPException(status_code=410, detail=GONE)
    version = await repo.set_password(user["_id"], hash_password(body.password))
    await repo.audit("invite_accepted" if tok["purpose"] == "invite" else "password_reset", user)
    p = Principal(user_id=user["_id"], tenant_id=user.get("tenant_id"), role=Role(user["role"]), email=user["email"],
                  password_version=version)
    return await session_out(p, body.mode, response)


@router.post("/auth/forgot-password")
@limiter.limit(settings.login_rate_limit)
async def forgot_password(request: Request, body: ForgotPasswordIn):
    """Always the same answer, so nobody can find out which emails have accounts. The link goes by email only."""
    repo = AccountRepo()
    t = await repo.tenant_by_slug(body.tenant_slug.strip().lower()) if body.tenant_slug else None
    if not body.tenant_slug or (t and not t.get("suspended")):
        user = await repo.find_user(t["_id"] if t else None, body.email.strip().lower())
        if user and not user.get("disabled"):
            await issue_link(user, "reset", by=None, hours=RESET_HOURS_EMAILED, restaurant=t)
            await repo.audit("password_reset_requested", user, {"ip": request.client.host if request.client else None})
    return {"ok": True, "message": "If that account exists, we've emailed a link to reset the password."}


@router.post("/auth/change-password", response_model=TokenOut)
async def change_password(response: Response, body: ChangePasswordIn, p: Annotated[Principal, Depends(current_user)]):
    """Signed-in change (and the forced change after a temporary password). Other sessions are signed out;
    this one gets a fresh session."""
    repo = AccountRepo()
    h = await repo.password_hash(p.user_id)
    if not h or not verify_password(body.current_password, h):
        raise HTTPException(status_code=422, detail="Your current password isn't right.")
    if verify_password(body.new_password, h):
        raise HTTPException(status_code=422, detail="Choose a password different from the current one.")
    version = await repo.set_password(p.user_id, hash_password(body.new_password))
    await repo.audit("password_changed", await repo.get_user(p.user_id))
    return await session_out(p.model_copy(update={"password_version": version}), "cookie" if p.via_cookie else "bearer", response)


@router.post("/users/{user_id}/access-link", response_model=AccessLinkOut)
async def staff_access_link(user_id: str, p: Annotated[Principal, Depends(require_roles(Role.OWNER, Role.ADMIN))]):
    """A link to share with a staff member: an invite if they never set a password, otherwise a password reset.
    Only an owner can do this for an owner."""
    repo = TenantRepo(p)
    u = await repo.get_user(user_id)
    if not u:
        raise HTTPException(status_code=404, detail="User not found")
    if u["role"] == Role.OWNER.value and p.role != Role.OWNER:
        raise HTTPException(status_code=403, detail="Only an owner can do this for an owner")
    if u.get("disabled"):
        raise HTTPException(status_code=409, detail="This account is deactivated. Turn it back on first.")
    invite = await AccountRepo().password_hash(user_id) is None
    link = await issue_link(u, "invite" if invite else "reset", by=p.user_id, hours=INVITE_HOURS if invite else RESET_HOURS_SHARED,
                            restaurant=await repo.get_tenant())
    await repo.audit("access_link_created", {"user_id": user_id, "purpose": link.purpose})
    return link
