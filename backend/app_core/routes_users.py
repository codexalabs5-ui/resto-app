"""Tenant-scoped user CRUD. USR-01..05.

Only owner/admin can manage users. All reads/writes go through TenantRepo.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pymongo.errors import DuplicateKeyError

from .auth import hash_password, require_roles
from .accounts import INVITE_HOURS, issue_link
from .models import Principal, Role, UserCreate, UserCreatedOut, UserOut, UserPatch, new_id, utcnow
from .plans import enforce_limit
from .repository import TenantRepo

router = APIRouter()


def _to_out(u: dict) -> UserOut:
    return UserOut(
        id=u["_id"],
        tenant_id=u.get("tenant_id"),
        email=u["email"],
        role=u["role"],
        name=u["name"],
        phone=u.get("phone"),
        counter_ids=u.get("counter_ids", []),
        invite_pending=bool(u.get("invited_at")),
        disabled=u.get("disabled", False),
        created_at=u["created_at"],
    )


@router.get("/users", response_model=list[UserOut])
async def list_users(
    p: Annotated[Principal, Depends(require_roles(Role.OWNER, Role.ADMIN))],
):
    repo = TenantRepo(p)
    return [_to_out(u) for u in await repo.list_users()]


@router.post("/users", response_model=UserCreatedOut, status_code=201)
async def create_user(
    body: UserCreate,
    p: Annotated[Principal, Depends(require_roles(Role.OWNER, Role.ADMIN))],
):
    if body.role == Role.PLATFORM_SUPER_ADMIN:
        raise HTTPException(status_code=400, detail="Cannot create platform admins from tenant")
    repo = TenantRepo(p)
    if body.role == Role.OWNER and p.role != Role.OWNER:
        raise HTTPException(status_code=403, detail="Only an owner can add owners")
    await _check_counters(repo, body.counter_ids)
    await enforce_limit(repo, "staff")
    doc = {
        "_id": new_id(),
        "email": body.email,
        "email_lower": body.email.strip().lower(),
        "phone": body.phone,
        "role": body.role.value,
        "name": body.name,
        "counter_ids": body.counter_ids,
        "disabled": False,
        "created_at": utcnow(),
    }
    if body.password:  # a temporary password chosen by the owner/admin: must be changed at first sign-in
        doc.update(password_hash=hash_password(body.password), must_change_password=True)
    else:  # S2: invited; sets their own password from a one-time link
        doc["invited_at"] = utcnow()
    try:
        await repo.insert_user(doc)
    except DuplicateKeyError as e:
        raise HTTPException(status_code=409, detail=_dup_message(e))
    doc.pop("password_hash", None)
    link = None
    if not body.password:
        link = await issue_link(doc, "invite", by=p.user_id, hours=INVITE_HOURS, restaurant=await repo.get_tenant())
    await repo.audit("user_created", {"user_id": doc["_id"], "role": doc["role"], "invited": not body.password})
    return UserCreatedOut(**_to_out(doc).model_dump(), link=link)


def _dup_message(e: DuplicateKeyError) -> str:
    return "This mobile number is already used by someone in this restaurant" if "phone" in str(e) else "email already exists in this tenant"


@router.get("/users/{user_id}", response_model=UserOut)
async def get_user(
    user_id: str,
    p: Annotated[Principal, Depends(require_roles(Role.OWNER, Role.ADMIN))],
):
    repo = TenantRepo(p)
    u = await repo.get_user(user_id)
    if not u:
        raise HTTPException(status_code=404, detail="User not found")
    return _to_out(u)


async def _check_counters(repo: TenantRepo, counter_ids: list[str]) -> None:
    # Counters must exist in the caller's tenant; a Tenant B counter id is "unknown".
    if len(set(counter_ids)) != len(counter_ids) or (
        counter_ids and await repo.count("counters", {"_id": {"$in": counter_ids}}) != len(counter_ids)
    ):
        raise HTTPException(status_code=422, detail="Unknown counter")


@router.patch("/users/{user_id}", response_model=UserOut)
async def update_user(
    user_id: str,
    body: UserPatch,
    p: Annotated[Principal, Depends(require_roles(Role.OWNER, Role.ADMIN))],
):
    """USR-01/02: edit name, role, counters; disabled=true/false deactivates/reactivates."""
    repo = TenantRepo(p)
    target = await repo.get_user(user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    fields = body.model_dump(exclude_none=True)
    if user_id == p.user_id and ("role" in fields or fields.get("disabled")):
        raise HTTPException(status_code=400, detail="You can't change your own role or deactivate yourself")
    if p.role != Role.OWNER and (target["role"] == Role.OWNER.value or fields.get("role") == Role.OWNER):
        raise HTTPException(status_code=403, detail="Only an owner can change owners")
    if fields.get("role") == Role.PLATFORM_SUPER_ADMIN:
        raise HTTPException(status_code=400, detail="Cannot create platform admins from tenant")
    if "counter_ids" in fields:
        await _check_counters(repo, fields["counter_ids"])
    if "role" in fields:
        fields["role"] = fields["role"].value
    if fields.get("phone") == "":
        fields["phone"] = None  # cleared
    try:
        u = await repo.update_user(user_id, fields)
    except DuplicateKeyError as e:
        raise HTTPException(status_code=409, detail=_dup_message(e))
    await repo.audit("user_updated", {"user_id": user_id, "fields": sorted(fields)})
    return _to_out(u)


@router.post("/users/{user_id}/deactivate")
async def deactivate_user(
    user_id: str,
    p: Annotated[Principal, Depends(require_roles(Role.OWNER, Role.ADMIN))],
):
    # USR-01: deactivation takes effect on the user's very next request (see auth.current_user).
    if user_id == p.user_id:
        raise HTTPException(status_code=400, detail="Cannot deactivate yourself")
    repo = TenantRepo(p)
    if await repo.set_user_disabled(user_id, True) == 0:
        raise HTTPException(status_code=404, detail="User not found")
    await repo.audit("user_deactivated", {"user_id": user_id})
    return {"ok": True}


@router.delete("/users/{user_id}")
async def delete_user(
    user_id: str,
    p: Annotated[Principal, Depends(require_roles(Role.OWNER, Role.ADMIN))],
):
    if user_id == p.user_id:
        raise HTTPException(status_code=400, detail="Cannot delete yourself")
    repo = TenantRepo(p)
    n = await repo.delete_user(user_id)
    if n == 0:
        raise HTTPException(status_code=404, detail="User not found")
    return {"ok": True}
