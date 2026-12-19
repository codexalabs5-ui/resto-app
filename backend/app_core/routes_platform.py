"""S3a platform admin console: price plans, restaurant details and edits, and each restaurant's charges
(plan, custom price, discount, extra charges, free access / trial / paid-until). Every change needs a reason and
is written to the audit log. Owners see their own charges at GET /subscription.
"""
from datetime import timedelta
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from .auth import require_roles
from .models import AccessOut, PaymentMode, Principal, Role, TenantOut, new_id, utcnow
from .plans import (BillingUpdate, Charge, ChargeIn, Charges, Limits, PlanIn, PlanOut, PlanPatch, charges, plan_out)
from .repository import CatalogRepo, PlatformRepo, TenantRepo
from .routes_tenants import _to_out
from .subscriptions import COMP, PAID, TRIAL, access

router = APIRouter()
SuperAdmin = Annotated[Principal, Depends(require_roles(Role.PLATFORM_SUPER_ADMIN))]
BILLING_EVENTS = ["tenant_created", "tenant_signed_up", "tenant_edited", "tenant_suspended", "tenant_reactivated",
                  "billing_changed", "charge_added", "charge_removed", "email_verified"]


# ---------------- plans ----------------
@router.get("/plans", response_model=list[PlanOut])
async def list_plans(p: SuperAdmin):
    repo = PlatformRepo(p)
    return [plan_out(x, await repo.tenants_on_plan(x["_id"])) for x in await repo.list_plans()]


@router.post("/plans", response_model=PlanOut, status_code=201)
async def create_plan(body: PlanIn, p: SuperAdmin):
    repo = PlatformRepo(p)
    doc = {"_id": new_id(), **body.model_dump(), "name_lower": body.name.lower(), "active": True, "created_at": utcnow()}
    try:
        await repo.insert_plan(doc)
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="A plan with this name already exists")
    await repo.audit("plan_created", target_tenant_id=None, meta={"plan_id": doc["_id"], "name": doc["name"],
                                                                 "monthly_paise": doc["monthly_paise"]})
    return plan_out(doc)


@router.patch("/plans/{plan_id}", response_model=PlanOut)
async def update_plan(plan_id: str, body: PlanPatch, p: SuperAdmin):
    """A price change applies to every restaurant on the plan from its next bill (S3b invoices).
    A plan is never deleted: set active=false to stop offering it (restaurants on it keep it)."""
    repo = PlatformRepo(p)
    fields = body.model_dump(exclude_unset=True)
    if "name" in fields:
        fields["name"] = " ".join(fields["name"].split())
        fields["name_lower"] = fields["name"].lower()
    if "limits" in fields:
        fields["limits"] = Limits(**fields["limits"]).model_dump()
    before = await CatalogRepo().get_plan(plan_id)
    if not before:
        raise HTTPException(status_code=404, detail="Plan not found")
    try:
        doc = await repo.update_plan(plan_id, {**fields, "updated_at": utcnow()})
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="A plan with this name already exists")
    await repo.audit("plan_changed", target_tenant_id=None,
                     meta={"plan_id": plan_id, "before": {k: before.get(k) for k in fields}, "after": fields})
    return plan_out(doc, await repo.tenants_on_plan(plan_id))


# ---------------- restaurants ----------------
class OwnerOut(BaseModel):
    id: str
    name: str
    email: str
    phone: Optional[str] = None
    role: Role
    disabled: bool = False


class HistoryOut(BaseModel):
    event: str
    at: str
    by: Optional[str] = None
    meta: dict = Field(default_factory=dict)


class TenantDetailOut(BaseModel):
    tenant: TenantOut
    city: Optional[str] = None
    source: Optional[str] = None
    users: list[OwnerOut]
    counts: dict
    charges: Charges
    history: list[HistoryOut]


class TenantEdit(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    city: Optional[str] = Field(None, min_length=1, max_length=60)
    payment_mode: Optional[PaymentMode] = None
    reason: str = Field(..., min_length=3, max_length=300)


class TenantRow(TenantOut):
    city: Optional[str] = None
    plan_name: Optional[str] = None
    monthly_total_paise: int = 0
    owner_name: Optional[str] = None
    owner_email: Optional[str] = None


async def _tenant(repo: PlatformRepo, tenant_id: str) -> dict:
    t = await repo.get_tenant(tenant_id)
    if not t:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    return t


@router.get("/platform/tenants", response_model=list[TenantRow])
async def tenant_rows(p: SuperAdmin, status: Annotated[Optional[Literal["trial", "paid", "comp", "not_live", "suspended"]], Query()] = None,
                      q: Annotated[Optional[str], Query(max_length=60)] = None):
    """Restaurants list for the console: plan, monthly charge, owner. Filter by status or search name / code / city."""
    repo = PlatformRepo(p)
    plans = {x["_id"]: x for x in await repo.list_plans()}
    rows = []
    for t in await repo.list_tenants():
        a = access(t)
        if status == "suspended" and not t.get("suspended") or status == "not_live" and a["live"]:
            continue
        if status in (TRIAL, PAID, COMP) and a["plan"] != status:
            continue
        if q and q.lower() not in f"{t['name']} {t['slug']} {t.get('city', '')}".lower():
            continue
        owner = next((u for u in await repo.tenant_users(t["_id"]) if u["role"] == Role.OWNER.value), None)
        plan = plans.get(t.get("plan_id"))
        rows.append(TenantRow(**_to_out(t).model_dump(), city=t.get("city"), plan_name=plan["name"] if plan else None,
                              monthly_total_paise=charges(t, plan).monthly_total_paise,
                              owner_name=owner and owner["name"], owner_email=owner and owner["email"]))
    return sorted(rows, key=lambda r: r.created_at, reverse=True)


async def _detail(repo: PlatformRepo, t: dict) -> TenantDetailOut:
    plan = await CatalogRepo().get_plan(t.get("plan_id"))
    hist = await repo.tenant_history(t["_id"], BILLING_EVENTS)
    return TenantDetailOut(
        tenant=_to_out(t), city=t.get("city"), source=t.get("source"),
        users=[OwnerOut(id=u["_id"], name=u["name"], email=u["email"], phone=u.get("phone"), role=u["role"],
                        disabled=u.get("disabled", False)) for u in await repo.tenant_users(t["_id"])],
        counts=await repo.tenant_counts(t["_id"], utcnow() - timedelta(days=30)),
        charges=charges(t, plan),
        history=[HistoryOut(event=h["event"], at=h["created_at"].isoformat(), by=h.get("actor_email"), meta=h.get("meta") or {})
                 for h in hist])


@router.get("/platform/tenants/{tenant_id}", response_model=TenantDetailOut)
async def tenant_detail(tenant_id: str, p: SuperAdmin):
    repo = PlatformRepo(p)
    return await _detail(repo, await _tenant(repo, tenant_id))


@router.patch("/platform/tenants/{tenant_id}", response_model=TenantDetailOut)
async def edit_tenant(tenant_id: str, body: TenantEdit, p: SuperAdmin):
    """Edit name, city and payment options. The restaurant code (slug) never changes: it is printed in every QR."""
    repo = PlatformRepo(p)
    before = await _tenant(repo, tenant_id)
    fields = body.model_dump(exclude_unset=True, exclude={"reason"}, mode="json")
    t = await repo.update_tenant(tenant_id, fields)
    await repo.audit("tenant_edited", target_tenant_id=tenant_id,
                     meta={"reason": body.reason, "before": {k: before.get(k) for k in fields}, "after": fields})
    return await _detail(repo, t)


@router.put("/platform/tenants/{tenant_id}/billing", response_model=TenantDetailOut)
async def update_billing(tenant_id: str, body: BillingUpdate, p: SuperAdmin):
    """Assign a plan, set a custom price or discount, change access (trial / paid until / free). Fields not sent stay."""
    repo = PlatformRepo(p)
    before = await _tenant(repo, tenant_id)
    sent = body.model_fields_set - {"reason"}
    if not sent:
        raise HTTPException(status_code=422, detail="Nothing to change")
    set_, unset = {}, []
    if "plan_id" in sent:
        if body.plan_id is None:
            unset.append("plan_id")
        else:
            plan = await CatalogRepo().get_plan(body.plan_id)
            if not plan:
                raise HTTPException(status_code=404, detail="Plan not found")
            if not plan.get("active", True) and before.get("plan_id") != body.plan_id:
                raise HTTPException(status_code=409, detail="This plan is no longer offered")
            set_["plan_id"] = body.plan_id
    for key in ("price_override_paise", "discount"):
        if key in sent:
            val = getattr(body, key)
            if val is None:
                unset.append(key)
            else:
                set_[key] = val.model_dump() if hasattr(val, "model_dump") else val
    if "note" in sent:
        set_["billing_note"] = body.note or None
    if body.access:
        a = body.access
        set_["plan"] = a.plan
        if a.plan == TRIAL:
            set_["trial_ends_at"] = a.until
        elif a.plan == PAID:
            set_["paid_until"] = a.until
        elif a.until is None:
            unset.append("comp_until")
        else:
            set_["comp_until"] = a.until
    elif "access" in sent:
        raise HTTPException(status_code=422, detail="access can't be cleared; choose trial, paid or free")
    t = await repo.update_tenant(tenant_id, set_, unset)
    keys = list(set_) + unset
    await repo.audit("billing_changed", target_tenant_id=tenant_id,
                     meta={"reason": body.reason, "before": {k: before.get(k) for k in keys},
                           "after": {**{k: set_.get(k) for k in set_}, **{k: None for k in unset}}})
    return await _detail(repo, t)


@router.post("/platform/tenants/{tenant_id}/charges", response_model=TenantDetailOut, status_code=201)
async def add_charge(tenant_id: str, body: ChargeIn, p: SuperAdmin):
    """An extra charge: monthly (an add-on, e.g. extra outlet) or one-time (e.g. setup and menu entry)."""
    repo = PlatformRepo(p)
    await _tenant(repo, tenant_id)
    c = Charge(id=new_id(), name=" ".join(body.name.split()), amount_paise=body.amount_paise, kind=body.kind, added_at=utcnow())
    t = await repo.push_charge(tenant_id, c.model_dump())
    await repo.audit("charge_added", target_tenant_id=tenant_id, meta={"reason": body.reason, **c.model_dump(mode="json")})
    return await _detail(repo, t)


@router.delete("/platform/tenants/{tenant_id}/charges/{charge_id}", response_model=TenantDetailOut)
async def remove_charge(tenant_id: str, charge_id: str, p: SuperAdmin, reason: Annotated[str, Query(min_length=3, max_length=300)]):
    repo = PlatformRepo(p)
    before = await _tenant(repo, tenant_id)
    gone = next((c for c in before.get("extra_charges", []) if c["id"] == charge_id), None)
    t = await repo.pull_charge(tenant_id, charge_id)
    if not t or not gone:
        raise HTTPException(status_code=404, detail="Charge not found")
    await repo.audit("charge_removed", target_tenant_id=tenant_id,
                     meta={"reason": reason, "id": charge_id, "name": gone["name"], "amount_paise": gone["amount_paise"]})
    return await _detail(repo, t)


# ---------------- the restaurant's own view ----------------
class SubscriptionOut(BaseModel):
    access: AccessOut
    charges: Charges
    usage: dict  # tables / staff / counters in use, next to the plan's limits


@router.get("/subscription", response_model=SubscriptionOut)
async def my_subscription(p: Annotated[Principal, Depends(require_roles(Role.OWNER, Role.ADMIN))]):
    repo = TenantRepo(p)
    t = await repo.get_tenant()
    plan = await CatalogRepo().get_plan(t.get("plan_id"))
    usage = {"tables": await repo.count("tables", {}), "staff": len(await repo.list_users()), "counters": await repo.count("counters", {})}
    return SubscriptionOut(access=AccessOut(**access(t)), charges=charges(t, plan), usage=usage)
