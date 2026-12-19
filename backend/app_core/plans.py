"""S3a: fixed monthly price plans and each restaurant's charges, set by the platform admin.

A plan is a price list: monthly price (and optional yearly price) plus limits (tables, staff, counters).
Per restaurant the platform admin can assign a plan, set a custom monthly price, give a discount (percent or
rupees, optionally until a date), add extra charges (monthly or one-time), and give free access (subscriptions.py).

Monthly charge = (custom price, else plan price) - active discount + monthly extra charges; 0 while on free access.
One-time charges are listed separately (invoiced once, S3b). All money is integer paise. GST is added on the
invoice (S3b), not here.
"""
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator

from .models import utcnow
from .repository import CatalogRepo, TenantRepo
from .subscriptions import COMP, access

LimitKey = Literal["tables", "staff", "counters"]
LIMIT_LABEL = {"tables": "tables", "staff": "staff accounts", "counters": "counters"}
MAX_PAISE = 10_000_000  # ₹1,00,000 a month: a typo guard, not a business rule


class Limits(BaseModel):
    tables: Optional[int] = Field(None, ge=1, le=10_000)  # None = no limit
    staff: Optional[int] = Field(None, ge=1, le=10_000)
    counters: Optional[int] = Field(None, ge=1, le=1_000)


class PlanIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=60)
    description: str = Field("", max_length=300)
    monthly_paise: int = Field(..., ge=0, le=MAX_PAISE)
    yearly_paise: Optional[int] = Field(None, ge=0, le=12 * MAX_PAISE)
    limits: Limits = Field(default_factory=Limits)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return " ".join(v.split())


class PlanPatch(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=60)
    description: Optional[str] = Field(None, max_length=300)
    monthly_paise: Optional[int] = Field(None, ge=0, le=MAX_PAISE)
    yearly_paise: Optional[int] = Field(None, ge=0, le=12 * MAX_PAISE)
    limits: Optional[Limits] = None
    active: Optional[bool] = None


class PlanOut(BaseModel):
    id: str
    name: str
    description: str
    monthly_paise: int
    yearly_paise: Optional[int]
    limits: Limits
    active: bool
    restaurants: int = 0  # how many restaurants are on it
    created_at: datetime


class Discount(BaseModel):
    kind: Literal["percent", "amount"]
    value: int = Field(..., ge=1)  # percent 1-100, or paise off each month
    until: Optional[datetime] = None  # None = until removed
    label: str = Field("", max_length=80)  # e.g. "Launch offer"

    @model_validator(mode="after")
    def _check(self):
        if self.kind == "percent" and self.value > 100:
            raise ValueError("percent discount must be 1-100")
        if self.kind == "amount" and self.value > MAX_PAISE:
            raise ValueError("discount too large")
        return self


class AccessChange(BaseModel):
    """trial: free trial until `until`; paid: paid up to `until` (payment received by hand); comp: free access
    for good (until=None) or until a date."""
    plan: Literal["trial", "paid", "comp"]
    until: Optional[datetime] = None

    @model_validator(mode="after")
    def _check(self):
        if self.plan in ("trial", "paid") and self.until is None:
            raise ValueError("choose an end date")
        if self.until is not None:
            u = self.until if self.until.tzinfo else self.until.replace(tzinfo=timezone.utc)
            if u <= utcnow():
                raise ValueError("the end date must be in the future")
        return self


class BillingUpdate(BaseModel):
    """Only the fields sent are changed; send null to clear plan_id / price_override_paise / discount."""
    plan_id: Optional[str] = None
    price_override_paise: Optional[int] = Field(None, ge=0, le=MAX_PAISE)
    discount: Optional[Discount] = None
    access: Optional[AccessChange] = None
    note: Optional[str] = Field(None, max_length=500)
    reason: str = Field(..., min_length=3, max_length=300)  # recorded in the history


class ChargeIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    amount_paise: int = Field(..., ge=1, le=MAX_PAISE)
    kind: Literal["monthly", "one_time"]
    reason: str = Field(..., min_length=3, max_length=300)


class Charge(BaseModel):
    id: str
    name: str
    amount_paise: int
    kind: Literal["monthly", "one_time"]
    added_at: datetime


class ChargeLine(BaseModel):
    label: str
    amount_paise: int  # negative for a discount


class Charges(BaseModel):
    plan: Optional[PlanOut]
    price_override_paise: Optional[int]
    discount: Optional[Discount]
    discount_active: bool
    extra_charges: list[Charge]
    lines: list[ChargeLine]  # the monthly breakdown
    monthly_total_paise: int
    one_time_total_paise: int
    free: bool  # on free access: nothing to pay while it lasts
    note: Optional[str] = None


def plan_out(p: dict, restaurants: int = 0) -> PlanOut:
    return PlanOut(id=p["_id"], name=p["name"], description=p.get("description", ""), monthly_paise=p["monthly_paise"],
                   yearly_paise=p.get("yearly_paise"), limits=Limits(**(p.get("limits") or {})), active=p.get("active", True),
                   restaurants=restaurants, created_at=p["created_at"])


def _aware(d: Optional[datetime]) -> Optional[datetime]:
    return d.replace(tzinfo=timezone.utc) if d and d.tzinfo is None else d


def charges(tenant: dict, plan: Optional[dict], now: Optional[datetime] = None) -> Charges:
    now = now or utcnow()
    override = tenant.get("price_override_paise")
    base = override if override is not None else (plan["monthly_paise"] if plan else 0)
    d = Discount(**tenant["discount"]) if tenant.get("discount") else None
    d_active = bool(d) and (d.until is None or now < _aware(d.until))
    lines = []
    if plan or override is not None:
        lines.append(ChargeLine(label=f"{plan['name'] if plan else 'Subscription'}{' (custom price)' if override is not None else ''}",
                                amount_paise=base))
    off = 0
    if d and d_active:
        off = min(base, (base * d.value + 50) // 100 if d.kind == "percent" else d.value)  # half-up, never below 0
        lines.append(ChargeLine(label=d.label or (f"Discount {d.value}%" if d.kind == "percent" else "Discount"), amount_paise=-off))
    extras = [Charge(**c) for c in tenant.get("extra_charges", [])]
    for c in extras:
        if c.kind == "monthly":
            lines.append(ChargeLine(label=c.name, amount_paise=c.amount_paise))
    free = access(tenant, now)["plan"] == COMP
    monthly = 0 if free else base - off + sum(c.amount_paise for c in extras if c.kind == "monthly")
    return Charges(plan=plan_out(plan) if plan else None, price_override_paise=override, discount=d, discount_active=d_active,
                   extra_charges=extras, lines=lines, monthly_total_paise=monthly,
                   one_time_total_paise=sum(c.amount_paise for c in extras if c.kind == "one_time"), free=free,
                   note=tenant.get("billing_note"))


async def enforce_limit(repo: TenantRepo, key: LimitKey) -> None:
    """Refuse to add one more table / staff account / counter than the restaurant's plan allows.
    No plan assigned, or no limit on the plan = no limit."""
    t = await repo.get_tenant()
    plan = await CatalogRepo().get_plan(t.get("plan_id"))
    limit = ((plan or {}).get("limits") or {}).get(key)
    if limit is None:
        return
    used = len(await repo.list_users()) if key == "staff" else await repo.count(key, {})
    if used >= limit:
        raise HTTPException(status_code=403, detail={"code": "plan_limit", "message":
                            f"Your {plan['name']} plan allows up to {limit} {LIMIT_LABEL[key]}. Contact us to upgrade."})
