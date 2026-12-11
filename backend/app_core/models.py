"""Pydantic models for Milestone 1 (auth + tenants + users).

Requirement IDs:
- TEN-01..05: Tenant entity, slug, branding placeholders, payment mode
- USR-01..05: User, role, tenant scoping
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Literal, Optional
import uuid

from pydantic import BaseModel, EmailStr, Field, field_validator


class Role(str, Enum):
    OWNER = "owner"
    ADMIN = "admin"
    BILLING = "billing"
    COUNTER_STAFF = "counter_staff"
    PLATFORM_SUPER_ADMIN = "platform_super_admin"


class PaymentMode(str, Enum):
    UPI_ONLY = "UPI_ONLY"
    PAY_LATER_ONLY = "PAY_LATER_ONLY"
    BOTH = "BOTH"


# ---------- Tenant ----------
class TenantCreate(BaseModel):
    slug: str = Field(..., min_length=2, max_length=60, pattern=r"^[a-z0-9][a-z0-9-]*[a-z0-9]$")
    name: str = Field(..., min_length=1, max_length=120)
    vertical: Literal["restaurant"] = "restaurant"  # TEN-01; only vertical in this release
    payment_mode: PaymentMode = PaymentMode.BOTH
    logo_url: Optional[str] = None
    theme_preset: str = "terracotta"
    primary_color: str = "#D35400"


class TenantOut(BaseModel):
    id: str
    slug: str
    name: str
    payment_mode: PaymentMode
    logo_url: Optional[str] = None
    theme_preset: str
    primary_color: str
    suspended: bool = False
    created_at: datetime


# ---------- User ----------
class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=72)
    role: Role
    name: str = Field(..., min_length=1, max_length=120)
    counter_ids: list[str] = Field(default_factory=list)

    @field_validator("password")
    @classmethod
    def _no_control_chars(cls, v: str) -> str:
        if any(ord(c) < 32 for c in v):
            raise ValueError("password contains control characters")
        if len(v.encode()) > 72:  # bcrypt input limit
            raise ValueError("password is too long")
        return v


class UserPatch(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    role: Optional[Role] = None
    counter_ids: Optional[list[str]] = None
    disabled: Optional[bool] = None


class UserOut(BaseModel):
    id: str
    tenant_id: Optional[str] = None
    email: EmailStr
    role: Role
    name: str
    counter_ids: list[str] = Field(default_factory=list)
    disabled: bool = False
    created_at: datetime


# ---------- Auth ----------
class LoginIn(BaseModel):
    email: EmailStr
    password: str
    tenant_slug: Optional[str] = None  # omitted => platform super-admin login
    # "cookie" (web): token goes in an HttpOnly cookie, never in the body. "bearer" (native apps).
    mode: Literal["bearer", "cookie"] = "bearer"


class TokenOut(BaseModel):
    access_token: Optional[str] = None  # bearer mode only
    token_type: str = "bearer"
    expires_in: int
    csrf_token: Optional[str] = None  # cookie mode only
    user: "MeOut"


class MeOut(BaseModel):
    id: str
    tenant_id: Optional[str]
    tenant_slug: Optional[str]
    tenant_name: Optional[str]
    tenant_primary_color: Optional[str] = None
    tenant_logo_url: Optional[str] = None
    email: EmailStr
    role: Role
    name: str
    counter_ids: list[str] = Field(default_factory=list)
    tenant_theme_preset: Optional[str] = None
    tenant_font: Optional[str] = None
    tenant_theme: Optional[dict] = None  # resolved theme for the staff dashboards
    csrf_token: Optional[str] = None  # returned to the web app (cookie session) so it can sign writes


TokenOut.model_rebuild()


# ---------- Principal (not sent over the wire; derived from JWT) ----------
class Principal(BaseModel):
    user_id: str
    tenant_id: Optional[str]
    role: Role
    email: str
    counter_ids: list[str] = Field(default_factory=list)
    jti: str = ""
    exp: int = 0
    via_cookie: bool = False
    csrf: Optional[str] = None


def new_id() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
