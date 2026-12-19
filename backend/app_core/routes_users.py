"""Tenant-scoped user CRUD. USR-01..05.

Only owner/admin can manage users. All reads/writes go through TenantRepo.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pymongo.errors import DuplicateKeyError

from .auth import hash_password, require_roles
from .models import Principal, Role, UserCreate, UserOut, UserPatch, new_id, utcnow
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
        counter_ids=u.get("counter_ids", []),
        disabled=u.get("disabled", False),
        created_at=u["created_at"],
    )


@router.get("/users", response_model=list[UserOut])
async def list_users(
    p: Annotated[Principal, Depends(require_roles(Role.OWNER, Role.ADMIN))],
):
    repo = TenantRepo(p)
    return [_to_out(u) for u in await repo.list_users()]


@router.post("/users", response_model=UserOut, status_code=201)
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
        "password_hash": hash_password(body.password),
        "role": body.role.value,
        "name": body.name,
        "counter_ids": body.counter_ids,
        "disabled": False,
        "created_at": utcnow(),
    }
    try:
        await repo.insert_user(doc)
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="email already exists in this tenant")
    doc.pop("password_hash", None)
    return _to_out(doc)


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
    u = await repo.update_user(user_id, fields)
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
