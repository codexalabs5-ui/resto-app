"""Counters, categories, menu items, image uploads and file serving. MNU-01..06, TEN-03."""
from io import BytesIO
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile
from PIL import Image, UnidentifiedImageError
from pymongo.errors import DuplicateKeyError

from .auth import require_roles
from .config import settings
from .models import Principal, Role, new_id, utcnow
from .models_menu import (
    CategoryIn, CategoryOut, CategoryPatch, CounterIn, CounterOut, CounterPatch,
    ItemIn, ItemOut, ItemPatch, UploadOut, out,
)
from .money import line_tax
from .plans import enforce_limit
from .repository import TenantRepo
from .storage import CONTENT_TYPES, KEY_RE, get_storage, new_key, public_url

router = APIRouter()
ADMINS = (Role.OWNER, Role.ADMIN)
STAFF = (Role.OWNER, Role.ADMIN, Role.BILLING, Role.COUNTER_STAFF)
Admin = Annotated[Principal, Depends(require_roles(*ADMINS))]
Staff = Annotated[Principal, Depends(require_roles(*STAFF))]
IMAGE_FORMATS = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}


def _dup(what: str) -> HTTPException:
    return HTTPException(status_code=409, detail=f"A {what} with this name already exists")


async def _not_found(doc, what: str):
    if not doc:
        raise HTTPException(status_code=404, detail=f"{what} not found")
    return doc


def _counter_scope(p: Principal, field: str) -> dict:
    """Counter staff only ever see their own counters (USR-02)."""
    return {field: {"$in": p.counter_ids}} if p.role == Role.COUNTER_STAFF else {}


# ---------- counters ----------
@router.get("/counters", response_model=list[CounterOut])
async def list_counters(p: Staff):
    repo = TenantRepo(p)
    return [out(CounterOut, d) for d in await repo.find("counters", _counter_scope(p, "_id"), sort=[("name_lower", 1)])]


@router.post("/counters", response_model=CounterOut, status_code=201)
async def create_counter(body: CounterIn, p: Admin):
    await enforce_limit(TenantRepo(p), "counters")
    doc = {"_id": new_id(), "name": body.name, "name_lower": body.name.lower(), "active": body.active, "created_at": utcnow()}
    try:
        return out(CounterOut, await TenantRepo(p).insert("counters", doc))
    except DuplicateKeyError:
        raise _dup("counter")


@router.patch("/counters/{counter_id}", response_model=CounterOut)
async def update_counter(counter_id: str, body: CounterPatch, p: Admin):
    fields = body.model_dump(exclude_none=True)
    if "name" in fields:
        fields["name_lower"] = fields["name"].lower()
    try:
        return out(CounterOut, await _not_found(await TenantRepo(p).update("counters", counter_id, fields), "Counter"))
    except DuplicateKeyError:
        raise _dup("counter")


@router.delete("/counters/{counter_id}")
async def delete_counter(counter_id: str, p: Admin):
    repo = TenantRepo(p)
    await _not_found(await repo.get("counters", counter_id), "Counter")
    n = await repo.count("menu_items", {"counter_id": counter_id})
    if n:  # TC-MNU-05
        raise HTTPException(status_code=409, detail=f"{n} menu item(s) still use this counter. Move them first.")
    await repo.delete("counters", counter_id)
    return {"ok": True}


# ---------- categories ----------
@router.get("/categories", response_model=list[CategoryOut])
async def list_categories(p: Staff):
    docs = await TenantRepo(p).find("categories", sort=[("sort_order", 1), ("name_lower", 1)])
    return [out(CategoryOut, d) for d in docs]


@router.post("/categories", response_model=CategoryOut, status_code=201)
async def create_category(body: CategoryIn, p: Admin):
    doc = {"_id": new_id(), "name": body.name, "name_lower": body.name.lower(), "sort_order": body.sort_order, "created_at": utcnow()}
    try:
        return out(CategoryOut, await TenantRepo(p).insert("categories", doc))
    except DuplicateKeyError:
        raise _dup("category")


@router.patch("/categories/{category_id}", response_model=CategoryOut)
async def update_category(category_id: str, body: CategoryPatch, p: Admin):
    fields = body.model_dump(exclude_none=True)
    if "name" in fields:
        fields["name_lower"] = fields["name"].lower()
    try:
        return out(CategoryOut, await _not_found(await TenantRepo(p).update("categories", category_id, fields), "Category"))
    except DuplicateKeyError:
        raise _dup("category")


@router.delete("/categories/{category_id}")
async def delete_category(category_id: str, p: Admin):
    repo = TenantRepo(p)
    await _not_found(await repo.get("categories", category_id), "Category")
    n = await repo.count("menu_items", {"category_id": category_id})
    if n:
        raise HTTPException(status_code=409, detail=f"{n} menu item(s) are in this category. Move them first.")
    await repo.delete("categories", category_id)
    return {"ok": True}


# ---------- menu items ----------
def _item_out(d: dict) -> ItemOut:
    tax = line_tax(d["price_paise"], 1, d["tax_rate"])
    return out(ItemOut, d, tax_paise=tax, price_with_tax_paise=d["price_paise"] + tax, image_url=public_url(d.get("image_key")))


async def _check_refs(repo: TenantRepo, fields: dict) -> None:
    # References must belong to the caller's tenant (a Tenant B id simply isn't found).
    if "category_id" in fields and not await repo.get("categories", fields["category_id"]):
        raise HTTPException(status_code=422, detail="Unknown category")
    if "counter_id" in fields and not await repo.get("counters", fields["counter_id"]):
        raise HTTPException(status_code=422, detail="Unknown counter")
    if "image_key" in fields and not await repo.owns_file(fields["image_key"]):
        raise HTTPException(status_code=422, detail="Unknown image")


@router.get("/menu-items", response_model=list[ItemOut])
async def list_items(p: Staff):
    docs = await TenantRepo(p).find("menu_items", _counter_scope(p, "counter_id"), sort=[("name_lower", 1)])
    return [_item_out(d) for d in docs]


@router.post("/menu-items", response_model=ItemOut, status_code=201)
async def create_item(body: ItemIn, p: Admin):
    repo = TenantRepo(p)
    fields = body.model_dump()
    await _check_refs(repo, fields)
    doc = {"_id": new_id(), **fields, "name_lower": body.name.lower(), "created_at": utcnow()}
    try:
        return _item_out(await repo.insert("menu_items", doc))
    except DuplicateKeyError:
        raise _dup("menu item")


@router.patch("/menu-items/{item_id}", response_model=ItemOut)
async def update_item(item_id: str, body: ItemPatch, p: Admin):
    repo = TenantRepo(p)
    fields = body.model_dump(exclude_unset=True)
    for k in ("name", "category_id", "counter_id", "price_paise", "tax_rate", "is_veg", "available"):
        if k in fields and fields[k] is None:
            raise HTTPException(status_code=422, detail=f"{k} cannot be empty")
    await _check_refs(repo, fields)
    if "name" in fields:
        fields["name_lower"] = fields["name"].lower()
    try:
        return _item_out(await _not_found(await repo.update("menu_items", item_id, fields), "Menu item"))
    except DuplicateKeyError:
        raise _dup("menu item")


@router.delete("/menu-items/{item_id}")
async def delete_item(item_id: str, p: Admin):
    if not await TenantRepo(p).delete("menu_items", item_id):
        raise HTTPException(status_code=404, detail="Menu item not found")
    return {"ok": True}


# ---------- uploads & files ----------
@router.post("/uploads/images", response_model=UploadOut, status_code=201)
async def upload_image(file: UploadFile, p: Admin):
    """TEN-03 / MNU-06: PNG, JPEG or WebP up to MAX_UPLOAD_BYTES; content is verified, not just the name."""
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail=f"Image is larger than {settings.max_upload_bytes // (1024 * 1024)} MB")
    try:
        with Image.open(BytesIO(data)) as img:
            fmt = img.format
            img.verify()
    except (UnidentifiedImageError, OSError, SyntaxError):
        raise HTTPException(status_code=415, detail="File is not a PNG, JPEG or WebP image")
    if fmt not in IMAGE_FORMATS:
        raise HTTPException(status_code=415, detail="File is not a PNG, JPEG or WebP image")
    ext = IMAGE_FORMATS[fmt]
    key = new_key(ext)  # random public name: no tenant or record id in the URL
    repo = TenantRepo(p)
    get_storage().put(key, data, CONTENT_TYPES[ext])
    await repo.insert("files", {"_id": key, "created_at": utcnow()})
    return UploadOut(key=key, url=public_url(key))


@router.get("/files/{key:path}")
async def get_file(key: str):
    """Public read of uploaded images (logos/menu photos are shown to customers). Keys are unguessable."""
    if not KEY_RE.match(key):
        raise HTTPException(status_code=404, detail="Not found")
    data = get_storage().get(key)
    if data is None:
        raise HTTPException(status_code=404, detail="Not found")
    return Response(data, media_type=CONTENT_TYPES[key.rsplit(".", 1)[1]], headers={"Cache-Control": "public, max-age=31536000, immutable"})
