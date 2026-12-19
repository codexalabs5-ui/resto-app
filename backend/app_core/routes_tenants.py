"""Platform-level tenant CRUD (super-admin). Covers TEN-01..05, PLT-01..03."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pymongo.errors import DuplicateKeyError

from .auth import require_roles
from .models import AccessOut, Principal, Role, TenantCreate, TenantOut, new_id, utcnow
from .repository import PlatformRepo
from .storage import public_url
from .subscriptions import access, new_trial

router = APIRouter()


def _to_out(t: dict) -> TenantOut:
    return TenantOut(
        id=t["_id"],
        slug=t["slug"],
        name=t["name"],
        payment_mode=t["payment_mode"],
        logo_url=public_url(t.get("logo_key")),
        theme_preset=t.get("theme_preset", "terracotta"),
        primary_color=t.get("primary_color", "#D35400"),
        suspended=t.get("suspended", False),
        created_at=t["created_at"],
        access=AccessOut(**access(t)),
    )


@router.get("/tenants", response_model=list[TenantOut])
async def list_tenants(
    p: Annotated[Principal, Depends(require_roles(Role.PLATFORM_SUPER_ADMIN))],
):
    repo = PlatformRepo(p)
    return [_to_out(t) for t in await repo.list_tenants()]


@router.post("/tenants", response_model=TenantOut, status_code=201)
async def create_tenant(
    body: TenantCreate,
    p: Annotated[Principal, Depends(require_roles(Role.PLATFORM_SUPER_ADMIN))],
):
    doc = {
        "_id": new_id(),
        "slug": body.slug.lower(),
        "name": body.name,
        "vertical": body.vertical,
        "payment_mode": body.payment_mode.value,
        "logo_url": body.logo_url,
        "theme_preset": body.theme_preset,
        "primary_color": body.primary_color,
        "suspended": False,
        "created_at": utcnow(),
        "source": "platform_admin",
        **new_trial(),  # same free trial as a self sign-up; the platform admin can change the plan (S3)
    }
    repo = PlatformRepo(p)
    try:
        await repo.insert_tenant(doc)
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="slug already taken")
    await repo.audit("tenant_created", target_tenant_id=doc["_id"], meta={"slug": doc["slug"]})
    return _to_out(doc)


@router.get("/tenants/{tenant_id}", response_model=TenantOut)
async def get_tenant(
    tenant_id: str,
    p: Annotated[Principal, Depends(require_roles(Role.PLATFORM_SUPER_ADMIN))],
):
    t = await PlatformRepo(p).get_tenant(tenant_id)
    if not t:
        raise HTTPException(status_code=404, detail="Tenant not found")
    return _to_out(t)


async def _set_suspended(tenant_id: str, suspended: bool, p: Principal) -> TenantOut:
    repo = PlatformRepo(p)
    t = await repo.set_suspended(tenant_id, suspended)
    if not t:
        raise HTTPException(status_code=404, detail="Tenant not found")
    await repo.audit("tenant_suspended" if suspended else "tenant_reactivated", target_tenant_id=tenant_id)
    return _to_out(t)


@router.post("/tenants/{tenant_id}/suspend", response_model=TenantOut)
async def suspend_tenant(
    tenant_id: str,
    p: Annotated[Principal, Depends(require_roles(Role.PLATFORM_SUPER_ADMIN))],
):
    return await _set_suspended(tenant_id, True, p)


@router.post("/tenants/{tenant_id}/reactivate", response_model=TenantOut)
async def reactivate_tenant(
    tenant_id: str,
    p: Annotated[Principal, Depends(require_roles(Role.PLATFORM_SUPER_ADMIN))],
):
    return await _set_suspended(tenant_id, False, p)
