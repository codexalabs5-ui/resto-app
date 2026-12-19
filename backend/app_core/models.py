"""Pydantic models for Milestone 1 (auth + tenants + users).

Requirement IDs:
- TEN-01..05: Tenant entity, slug, branding placeholders, payment mode
- USR-01..05: User, role, tenant scoping
"""

from datetime import datetime, timezone
import re
from enum import Enum
from typing import Literal, Optional
import uuid

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator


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
class AccessOut(BaseModel):
    plan: Literal["trial", "paid", "comp"]
    trial_ends_at: Optional[datetime] = None
    paid_until: Optional[datetime] = None
    comp_until: Optional[datetime] = None
    days_left: Optional[int] = None
    email_verified: bool
    live: bool
    blockers: list[str] = Field(default_factory=list)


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
    access: Optional[AccessOut] = None  # plan + whether customers can order (S1)


# ---------- User ----------
def check_password(v: str) -> str:
    if any(ord(c) < 32 for c in v):
        raise ValueError("password contains control characters")
    if len(v.encode()) > 72:  # bcrypt input limit
        raise ValueError("password is too long")
    return v


def check_phone(v: Optional[str]) -> Optional[str]:
    """Indian mobile number, stored as +91XXXXXXXXXX (accepts 98765 43210, 098765..., +91-98765...)."""
    if v is None or not v.strip():
        return None
    compact = re.sub(r"[\s()-]", "", v)
    if not re.fullmatch(r"(?:\+91|0)?[6-9]\d{9}", compact):
        raise ValueError("Enter a 10-digit Indian mobile number")
    return normalize_phone(compact)


class UserCreate(BaseModel):
    """S2: leave password out to create an invited account (the person sets their own password from a one-time
    link). If the owner/admin types a temporary password instead, it must be changed at first sign-in."""
    email: EmailStr
    password: Optional[str] = Field(None, min_length=8, max_length=72)
    role: Role
    name: str = Field(..., min_length=1, max_length=120)
    phone: Optional[str] = Field(None, max_length=20)
    counter_ids: list[str] = Field(default_factory=list)

    @field_validator("password")
    @classmethod
    def _password(cls, v: Optional[str]) -> Optional[str]:
        return v if v is None else check_password(v)

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: Optional[str]) -> Optional[str]:
        return check_phone(v)


class UserPatch(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    phone: Optional[str] = Field(None, max_length=20)  # "" clears it
    role: Optional[Role] = None
    counter_ids: Optional[list[str]] = None
    disabled: Optional[bool] = None

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: Optional[str]) -> Optional[str]:
        return "" if v is not None and not v.strip() else check_phone(v)


class UserOut(BaseModel):
    id: str
    tenant_id: Optional[str] = None
    email: EmailStr
    role: Role
    name: str
    phone: Optional[str] = None
    counter_ids: list[str] = Field(default_factory=list)
    disabled: bool = False
    invite_pending: bool = False  # S2: invited, hasn't set a password yet
    created_at: datetime


class AccessLinkOut(BaseModel):
    """S2: a one-time link to share (WhatsApp / copy): `invite` sets a first password, `reset` a new one."""
    url: str
    purpose: Literal["invite", "reset"]
    expires_at: datetime
    emailed: bool = False


class UserCreatedOut(UserOut):
    link: Optional[AccessLinkOut] = None  # present for invited accounts


class SetPasswordIn(BaseModel):
    token: str = Field(..., min_length=20, max_length=200)
    password: str = Field(..., min_length=8, max_length=72)
    mode: Literal["bearer", "cookie"] = "bearer"

    _pw = field_validator("password")(check_password)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=72)
    new_password: str = Field(..., min_length=8, max_length=72)

    _pw = field_validator("new_password")(check_password)


class ForgotPasswordIn(BaseModel):
    email: EmailStr
    tenant_slug: Optional[str] = Field(None, max_length=60)  # omitted => platform admin


# ---------- Auth ----------
class LoginIn(BaseModel):
    """Sign in with email OR (S2, USR-03) mobile number, plus password."""
    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(None, max_length=20)
    password: str
    tenant_slug: Optional[str] = None  # omitted => platform super-admin login
    # "cookie" (web): token goes in an HttpOnly cookie, never in the body. "bearer" (native apps).
    mode: Literal["bearer", "cookie"] = "bearer"

    @model_validator(mode="after")
    def _one_identifier(self):
        if not self.email and not self.phone:
            raise ValueError("enter your email or mobile number")
        if self.phone:
            self.phone = check_phone(self.phone)
        return self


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
    tenant_access: Optional[AccessOut] = None
    phone: Optional[str] = None
    must_change_password: bool = False  # S2: someone else chose this password; change it before going on  # plan, trial days left, go-live blockers (staff of a restaurant)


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
    password_version: int = 0


def new_id() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------- S1: restaurant self sign-up ----------
def normalize_phone(v: str) -> str:
    """Indian mobile number as +91XXXXXXXXXX (accepts 98765 43210, 098765..., +91-98765...)."""
    digits = "".join(ch for ch in v if ch.isdigit())
    return "+91" + digits[-10:]


class SignupIn(BaseModel):
    restaurant_name: str = Field(..., min_length=2, max_length=120)
    owner_name: str = Field(..., min_length=1, max_length=120)
    email: EmailStr
    phone: str = Field(..., max_length=20)
    city: str = Field(..., min_length=1, max_length=60)
    password: str = Field(..., min_length=8, max_length=72)
    mode: Literal["bearer", "cookie"] = "bearer"

    @field_validator("restaurant_name", "owner_name", "city")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("required")
        return v

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        compact = re.sub(r"[\s()-]", "", v)
        if not re.fullmatch(r"(?:\+91|0)?[6-9]\d{9}", compact):
            raise ValueError("Enter a 10-digit Indian mobile number")
        return normalize_phone(compact)


class VerifyEmailIn(BaseModel):
    code: str = Field(..., pattern=r"^\d{6}$")


class OnboardingStep(BaseModel):
    key: str
    label: str
    done: bool
    optional: bool = False


class OnboardingOut(BaseModel):
    access: AccessOut
    steps: list[OnboardingStep]
    complete: bool

