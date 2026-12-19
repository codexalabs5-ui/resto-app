"""Auth helpers: password hashing (bcrypt), JWT (PyJWT), RBAC dependency.

Reusable `AuthProvider` interface so OAuth/SSO can replace password auth later.
"""

import secrets
import uuid
from abc import ABC, abstractmethod
from datetime import timedelta
from hmac import compare_digest
from typing import Annotated, Callable, Literal, Optional

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import settings
from .db import db
from .models import Principal, Role, utcnow

BCRYPT_ROUNDS = 12
# Native apps send `Authorization: Bearer`; the web app uses this HttpOnly cookie.
SESSION_COOKIE = "re_session"
CSRF_HEADER = "X-CSRF-Token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
bearer = HTTPBearer(auto_error=False)


def hash_password(p: str) -> str:
    # bcrypt>=5 raises ValueError for >72-byte input instead of silently truncating;
    # models.UserCreate rejects those before we get here.
    return bcrypt.hashpw(p.encode(), bcrypt.gensalt(rounds=BCRYPT_ROUNDS)).decode()


def verify_password(p: str, h: str) -> bool:
    try:
        return bcrypt.checkpw(p.encode(), h.encode())
    except ValueError:  # >72 bytes or malformed hash
        return False


class AuthProvider(ABC):
    """Pluggable: replace with OAuth/SSO provider; routes depend only on this."""

    @abstractmethod
    async def authenticate(self, email: Optional[str], password: str, tenant_id: Optional[str],
                           phone: Optional[str] = None) -> Optional[Principal]:
        ...


class PasswordAuthProvider(AuthProvider):
    async def authenticate(self, email: Optional[str], password: str, tenant_id: Optional[str],
                           phone: Optional[str] = None) -> Optional[Principal]:
        """Email or (USR-03) mobile number within the tenant. Invited accounts have no password until they set one."""
        who = {"email_lower": email.strip().lower()} if email else {"phone": phone}
        u = await db.users.find_one({**who, "tenant_id": tenant_id, "disabled": {"$ne": True}})
        if not u or not u.get("password_hash") or not verify_password(password, u["password_hash"]):
            return None
        return Principal(user_id=u["_id"], tenant_id=u.get("tenant_id"), role=Role(u["role"]), email=u["email"],
                         password_version=u.get("password_version", 0))


provider: AuthProvider = PasswordAuthProvider()


def issue_access_token(p: Principal, mode: Literal["bearer", "cookie"] = "bearer") -> tuple[str, int, Optional[str]]:
    """Returns (jwt, expires_in, csrf_token). Cookie-mode tokens carry a CSRF secret bound into the signed claims."""
    now = utcnow()
    expires_in = settings.access_token_minutes * 60
    claims = {
        "sub": p.user_id,
        "tenant_id": p.tenant_id,
        "role": p.role.value,
        "email": p.email,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=expires_in)).timestamp()),
        "jti": uuid.uuid4().hex,  # lets logout revoke this exact token
        "pwv": p.password_version,  # S2: changes when the password does
        "mode": mode,
    }
    csrf = secrets.token_urlsafe(32) if mode == "cookie" else None
    if csrf:
        claims["csrf"] = csrf
    return jwt.encode(claims, settings.jwt_secret, algorithm=settings.jwt_algorithm), expires_in, csrf


def set_session_cookie(response: Response, token: str, max_age: int) -> None:
    response.set_cookie(
        SESSION_COOKIE, token, max_age=max_age, path="/api",
        httponly=True, secure=settings.cookie_secure, samesite="strict",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/api", httponly=True, secure=settings.cookie_secure, samesite="strict")


def _unauthorized(detail: str = "Invalid or expired token") -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail, headers={"WWW-Authenticate": "Bearer"})


async def current_user(
    request: Request,
    creds: Annotated[Optional[HTTPAuthorizationCredentials], Depends(bearer)],
) -> Principal:
    via_cookie = creds is None
    token = creds.credentials if creds else request.cookies.get(SESSION_COOKIE)
    if not token:
        raise _unauthorized("Not authenticated")
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],  # explicit allow-list; blocks alg=none / alg swap
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={"require": ["exp", "iat", "iss", "aud", "sub", "jti"]},
        )
    except jwt.PyJWTError:
        raise _unauthorized()
    # A token is only valid on the channel it was issued for (cookie vs bearer header).
    if claims.get("mode", "bearer") != ("cookie" if via_cookie else "bearer"):
        raise _unauthorized()
    # CSRF: the browser sends the cookie automatically, so state-changing cookie requests
    # must also echo the CSRF secret, which only our own page can read (from /me or login).
    if via_cookie and request.method not in SAFE_METHODS:
        sent = request.headers.get(CSRF_HEADER, "")
        if not compare_digest(sent.encode(), str(claims.get("csrf", "")).encode()) or not sent:
            raise HTTPException(status_code=403, detail="CSRF token missing or invalid")
    if await db.revoked_tokens.find_one({"_id": claims["jti"]}, {"_id": 1}):
        raise _unauthorized("Session has been logged out")
    # Re-read identity on every request so deactivation (TC-USR-02), role
    # changes and tenant suspension (TEN-05) take effect immediately, and the
    # tenant/role used for scoping always comes from the DB, not the token.
    u = await db.users.find_one({"_id": claims["sub"]}, {"password_hash": 0})
    if not u or u.get("disabled"):
        raise HTTPException(status_code=401, detail="Account disabled or removed")
    # S2: a password change or reset bumps password_version, which signs out every session issued before it.
    if claims.get("pwv", 0) != u.get("password_version", 0):
        raise _unauthorized("Your password was changed. Please sign in again.")
    if u.get("tenant_id"):
        t = await db.tenants.find_one({"_id": u["tenant_id"]}, {"suspended": 1})
        if not t or t.get("suspended"):
            raise HTTPException(status_code=403, detail="Tenant is suspended")
    return Principal(
        user_id=u["_id"], tenant_id=u.get("tenant_id"), role=Role(u["role"]), email=u["email"],
        counter_ids=u.get("counter_ids", []), jti=claims["jti"], exp=claims["exp"], via_cookie=via_cookie, csrf=claims.get("csrf"),
        password_version=u.get("password_version", 0),
    )


def require_roles(*allowed: Role) -> Callable:
    async def dep(p: Annotated[Principal, Depends(current_user)]) -> Principal:
        if p.role not in allowed:
            raise HTTPException(status_code=403, detail="Insufficient role")
        return p

    return dep
