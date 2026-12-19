"""Single tenant-scoped data-access layer.

Every tenant-owned read/write for routes goes through TenantRepo.
A route must NEVER call db.<collection> directly for tenant-scoped data.
This is how MongoDB enforces what PostgreSQL would via Row-Level Security.

Platform super-admin uses PlatformRepo which requires explicit audit on
cross-tenant actions (see suspend/reactivate in later milestones).
"""

from typing import Any, Optional

from fastapi import HTTPException
from pymongo import ReturnDocument

from .db import db
from .models import Principal, Role, utcnow
from .subscriptions import is_live

TENANT_COLLECTIONS = frozenset({
    "counters", "categories", "menu_items", "tables",
    "table_sessions", "orders", "tickets", "idempotency_keys", "sequences", "files", "session_members", "bills",
    "online_payments", "payment_events", "tenant_theme_entitlements",
})


class TenantRepo:
    def __init__(self, principal: Principal):
        if not principal.tenant_id:
            raise HTTPException(status_code=403, detail="Tenant context required")
        self.p = principal
        self.tenant_id = principal.tenant_id

    @classmethod
    def for_customer(cls, tenant_id: str) -> "TenantRepo":
        """Scope for an anonymous customer, only after PublicRepo resolved slug + table token to this tenant."""
        repo = cls.__new__(cls)
        repo.p = None
        repo.tenant_id = tenant_id
        return repo

    def _scope(self, extra: Optional[dict] = None) -> dict:
        q: dict[str, Any] = {"tenant_id": self.tenant_id}
        if extra:
            q.update(extra)
        return q

    # ---- generic tenant-owned collections (Milestone 2) ----
    def _coll(self, name: str):
        if name not in TENANT_COLLECTIONS:
            raise ValueError(f"{name} is not a tenant-scoped collection")
        return db[name]

    async def find(self, coll: str, extra: Optional[dict] = None, sort: Optional[list] = None) -> list[dict]:
        cur = self._coll(coll).find(self._scope(extra))
        if sort:
            cur = cur.sort(sort)
        return await cur.to_list(2000)

    async def get(self, coll: str, doc_id: str) -> Optional[dict]:
        return await self._coll(coll).find_one(self._scope({"_id": doc_id}))

    async def count(self, coll: str, extra: dict) -> int:
        return await self._coll(coll).count_documents(self._scope(extra))

    async def insert(self, coll: str, doc: dict) -> dict:
        doc["tenant_id"] = self.tenant_id  # never trust a caller-supplied tenant_id
        await self._coll(coll).insert_one(doc)
        return doc

    async def update(self, coll: str, doc_id: str, fields: dict) -> Optional[dict]:
        fields = {k: v for k, v in fields.items() if k not in ("_id", "tenant_id")}
        return await self._coll(coll).find_one_and_update(
            self._scope({"_id": doc_id}), {"$set": fields}, return_document=ReturnDocument.AFTER
        )

    async def delete(self, coll: str, doc_id: str) -> int:
        return (await self._coll(coll).delete_one(self._scope({"_id": doc_id}))).deleted_count

    async def owns_file(self, key: Optional[str]) -> bool:
        return key is None or bool(await self.find_one("files", {"_id": key}))

    async def find_one(self, coll: str, extra: dict, sort: Optional[list] = None) -> Optional[dict]:
        return await self._coll(coll).find_one(self._scope(extra), sort=sort)

    async def insert_many(self, coll: str, docs: list[dict]) -> None:
        for d in docs:
            d["tenant_id"] = self.tenant_id
        if docs:
            await self._coll(coll).insert_many(docs)

    async def update_where(self, coll: str, doc_id: str, expect: dict, fields: dict) -> Optional[dict]:
        """Compare-and-set: updates only if the document still matches `expect` (e.g. its current status)."""
        fields = {k: v for k, v in fields.items() if k not in ("_id", "tenant_id")}
        return await self._coll(coll).find_one_and_update(
            self._scope({**expect, "_id": doc_id}), {"$set": fields}, return_document=ReturnDocument.AFTER
        )

    async def modify(self, coll: str, doc_id: str, expect: dict, ops: dict) -> Optional[dict]:
        """Compare-and-update with raw operators ($inc/$push/$set); tenant_id and _id can't be touched."""
        for op in ops.values():
            if "tenant_id" in op or "_id" in op:
                raise ValueError("cannot modify tenant_id/_id")
        return await self._coll(coll).find_one_and_update(
            self._scope({**expect, "_id": doc_id}), ops, return_document=ReturnDocument.AFTER
        )

    async def increment(self, coll: str, doc_id: str, field: str, by: int = 1) -> Optional[dict]:
        return await self._coll(coll).find_one_and_update(
            self._scope({"_id": doc_id}), {"$inc": {field: by}}, return_document=ReturnDocument.AFTER
        )

    async def update_many(self, coll: str, extra: dict, fields: dict) -> int:
        fields = {k: v for k, v in fields.items() if k not in ("_id", "tenant_id")}
        return (await self._coll(coll).update_many(self._scope(extra), {"$set": fields})).modified_count

    async def next_numbers(self, name: str, n: int = 1) -> list[int]:
        """Reserve n consecutive per-tenant numbers (ORD-07). Atomic $inc, so parallel callers never share one."""
        doc = await self._coll("sequences").find_one_and_update(
            {"_id": f"{self.tenant_id}:{name}", "tenant_id": self.tenant_id}, {"$inc": {"seq": n}},
            upsert=True, return_document=ReturnDocument.AFTER,
        )
        return list(range(doc["seq"] - n + 1, doc["seq"] + 1))

    async def retire_token(self, token: str, table_id: str) -> None:
        await db.retired_tokens.insert_one(
            {"_id": token, "tenant_id": self.tenant_id, "table_id": table_id, "retired_at": utcnow()}
        )

    # ---- own tenant record (branding) ----
    async def get_tenant(self) -> dict:
        return await db.tenants.find_one({"_id": self.tenant_id})

    async def update_tenant(self, fields: dict) -> dict:
        fields = {k: v for k, v in fields.items() if k in ("theme_preset", "primary_color", "font", "logo_key", "session_expiry_minutes",
                                                 "presence_mode", "presence_radius_m", "latitude", "longitude", "service_charge_bps",
                                                 "service_charge_taxable", "payment_mode", "payment_expiry_minutes")}
        return await db.tenants.find_one_and_update(
            {"_id": self.tenant_id}, {"$set": fields}, return_document=ReturnDocument.AFTER
        )

    async def update_user(self, user_id: str, fields: dict) -> Optional[dict]:
        fields = {k: v for k, v in fields.items() if k in ("name", "phone", "role", "counter_ids", "disabled")}
        return await db.users.find_one_and_update(
            self._scope({"_id": user_id}), {"$set": fields},
            projection={"password_hash": 0}, return_document=ReturnDocument.AFTER,
        )

    # ---- users ----
    async def list_users(self) -> list[dict]:
        return await db.users.find(self._scope(), {"password_hash": 0}).to_list(500)

    async def get_user(self, user_id: str) -> Optional[dict]:
        return await db.users.find_one(self._scope({"_id": user_id}), {"password_hash": 0})

    async def insert_user(self, doc: dict) -> None:
        # Caller must set tenant_id to this tenant; we enforce it.
        doc["tenant_id"] = self.tenant_id
        await db.users.insert_one(doc)

    async def set_user_disabled(self, user_id: str, disabled: bool) -> int:
        r = await db.users.update_one(self._scope({"_id": user_id}), {"$set": {"disabled": disabled}})
        return r.matched_count

    async def delete_user(self, user_id: str) -> int:
        r = await db.users.delete_one(self._scope({"_id": user_id}))
        return r.deleted_count

    async def audit(self, event: str, meta: Optional[dict] = None) -> None:
        """Staff actions record the user; customer (QR) actions have no user and put their member in meta."""
        await db.audit_logs.insert_one(
            {
                "event": event,
                "actor_id": self.p.user_id if self.p else None,
                "actor_email": self.p.email if self.p else None,
                "tenant_id": self.tenant_id,
                "meta": meta or {},
                "created_at": utcnow(),
            }
        )


class PublicRepo:
    """Unauthenticated customer reads. Always keyed by tenant slug AND token, so a token
    from one tenant can never resolve under another tenant's slug (TC-TBL-07)."""

    async def resolve_table(self, slug: str, token: str) -> tuple[str, Optional[dict], Optional[dict]]:
        tenant = await db.tenants.find_one({"slug": slug})
        if not tenant:
            return "unknown_restaurant", None, None
        if tenant.get("suspended"):
            return "restaurant_unavailable", tenant, None
        table = await db.tables.find_one({"tenant_id": tenant["_id"], "qr_token": token})
        if table and table.get("active", True) and not is_live(tenant):
            return "not_live", tenant, table  # real table, but no running trial / subscription (or email unverified)
        if not table:
            retired = await db.retired_tokens.find_one({"_id": token, "tenant_id": tenant["_id"]})
            return ("rotated" if retired else "invalid"), tenant, None
        if not table.get("active", True):
            return "inactive", tenant, table
        return "ok", tenant, table

    async def payment_tenant(self, provider: str, provider_ref: str) -> Optional[str]:
        """Webhooks carry no tenant: find which tenant owns this provider payment (then use that TenantRepo)."""
        doc = await db.online_payments.find_one({"provider": provider, "provider_ref": provider_ref}, {"tenant_id": 1})
        return doc["tenant_id"] if doc else None


async def active_tenant_ids() -> list[str]:
    """For system jobs (expiry sweep): ids of non-suspended tenants; each is then accessed through its own TenantRepo."""
    return [t["_id"] for t in await db.tenants.find({"suspended": {"$ne": True}}, {"_id": 1}).to_list(10_000)]


class SignupRepo:
    """S1 restaurant self sign-up: creates a new tenant and its first owner (no principal exists yet), and
    handles the owner's email verification codes. Every write names the tenant explicitly."""

    async def insert_tenant(self, doc: dict) -> None:
        await db.tenants.insert_one(doc)  # DuplicateKeyError on a taken slug

    async def delete_new_tenant(self, tenant_id: str) -> None:
        """Rollback of a sign-up that failed half-way (only ever a tenant created moments ago by this request)."""
        await db.counters.delete_many({"tenant_id": tenant_id})
        await db.tenants.delete_one({"_id": tenant_id, "source": "self_signup"})

    async def signup_owner_exists(self, email_lower: str, phone: str) -> Optional[str]:
        u = await db.users.find_one({"self_signup": True, "$or": [{"email_lower": email_lower}, {"phone": phone}]},
                                    {"email_lower": 1})
        if not u:
            return None
        return "email" if u["email_lower"] == email_lower else "phone"

    async def insert_owner(self, tenant_id: str, doc: dict) -> None:
        await db.users.insert_one({**doc, "tenant_id": tenant_id})  # DuplicateKeyError: one trial per email / phone

    async def insert_counter(self, tenant_id: str, doc: dict) -> None:
        await db.counters.insert_one({**doc, "tenant_id": tenant_id})

    async def get_tenant(self, tenant_id: str) -> Optional[dict]:
        return await db.tenants.find_one({"_id": tenant_id})

    async def get_user(self, user_id: str) -> Optional[dict]:
        return await db.users.find_one({"_id": user_id}, {"password_hash": 0})

    # ---- email verification codes ----
    async def add_code(self, doc: dict) -> None:
        await db.email_codes.insert_one(doc)

    async def latest_code(self, user_id: str) -> Optional[dict]:
        return await db.email_codes.find_one({"user_id": user_id}, sort=[("created_at", -1)])

    async def codes_since(self, user_id: str, since) -> int:
        return await db.email_codes.count_documents({"user_id": user_id, "created_at": {"$gte": since}})

    async def count_wrong_attempt(self, code_id: str) -> None:
        await db.email_codes.update_one({"_id": code_id}, {"$inc": {"attempts": 1}})

    async def mark_email_verified(self, user_id: str, tenant_id: str) -> None:
        await db.users.update_one({"_id": user_id, "tenant_id": tenant_id}, {"$set": {"email_verified": True}})
        await db.tenants.update_one({"_id": tenant_id}, {"$set": {"email_verified": True, "email_verified_at": utcnow()}})
        await db.email_codes.delete_many({"user_id": user_id})


class AccountRepo:
    """S2 one-time password links (invite / reset). A link is found by its token hash alone (the person isn't
    signed in), and then only ever touches the one user it was issued for, inside that user's tenant."""

    async def find_user(self, tenant_id: Optional[str], email_lower: str) -> Optional[dict]:
        return await db.users.find_one({"tenant_id": tenant_id, "email_lower": email_lower}, {"password_hash": 0})

    async def get_user(self, user_id: str) -> Optional[dict]:
        return await db.users.find_one({"_id": user_id}, {"password_hash": 0})

    async def password_hash(self, user_id: str) -> Optional[str]:
        u = await db.users.find_one({"_id": user_id}, {"password_hash": 1})
        return (u or {}).get("password_hash")

    async def tenant(self, tenant_id: Optional[str]) -> Optional[dict]:
        return await db.tenants.find_one({"_id": tenant_id}) if tenant_id else None

    async def tenant_by_slug(self, slug: str) -> Optional[dict]:
        return await db.tenants.find_one({"slug": slug})

    async def add_token(self, doc: dict) -> None:
        # one live link per user and purpose: a new link replaces the old one
        await db.user_tokens.delete_many({"user_id": doc["user_id"], "purpose": doc["purpose"], "used_at": None})
        await db.user_tokens.insert_one(doc)

    async def token(self, token_hash: str) -> Optional[dict]:
        return await db.user_tokens.find_one({"token_hash": token_hash})

    async def use_token(self, token_id: str) -> bool:
        r = await db.user_tokens.update_one({"_id": token_id, "used_at": None}, {"$set": {"used_at": utcnow()}})
        return r.modified_count == 1  # compare-and-set: a link works once, even if opened twice at the same moment

    async def set_password(self, user_id: str, password_hash: str) -> int:
        """Returns the new password_version: every session issued before this one stops working."""
        u = await db.users.find_one_and_update(
            {"_id": user_id}, {"$set": {"password_hash": password_hash, "password_changed_at": utcnow(), "must_change_password": False},
                               "$unset": {"invited_at": ""}, "$inc": {"password_version": 1}},
            projection={"password_version": 1}, return_document=ReturnDocument.AFTER)
        await db.user_tokens.delete_many({"user_id": user_id, "used_at": None})  # any other open link stops working
        return u["password_version"]

    async def audit(self, event: str, user: dict, meta: Optional[dict] = None) -> None:
        await db.audit_logs.insert_one({"event": event, "actor_id": user["_id"], "actor_email": user["email"],
                                        "tenant_id": user.get("tenant_id"), "meta": meta or {}, "created_at": utcnow()})


class CatalogRepo:
    """Platform theme catalogue (`themes`): not tenant-owned, readable by every tenant, written by migrations/seed."""

    async def list_themes(self) -> list[dict]:
        return await db.themes.find({}).sort("name", 1).to_list(200)

    async def get_theme(self, theme_id: str) -> Optional[dict]:
        return await db.themes.find_one({"_id": theme_id})

    async def get_plan(self, plan_id: Optional[str]) -> Optional[dict]:
        """S3a price plans are platform-level (like themes): any tenant may read its own assigned plan."""
        return await db.plans.find_one({"_id": plan_id}) if plan_id else None

    async def upsert_theme(self, definition: dict) -> None:
        await db.themes.replace_one({"_id": definition["id"]}, {"_id": definition["id"], **definition}, upsert=True)


class PlatformRepo:
    """Cross-tenant actions. Requires platform_super_admin."""

    def __init__(self, principal: Principal):
        if principal.role != Role.PLATFORM_SUPER_ADMIN:
            raise HTTPException(status_code=403, detail="Platform admin only")
        self.p = principal

    async def list_tenants(self) -> list[dict]:
        return await db.tenants.find({}).to_list(500)

    async def insert_tenant(self, doc: dict) -> None:
        await db.tenants.insert_one(doc)

    async def get_tenant(self, tenant_id: str) -> Optional[dict]:
        return await db.tenants.find_one({"_id": tenant_id})

    # ---- S3a: price plans (platform-level) and each restaurant's plan / charges ----
    async def list_plans(self) -> list[dict]:
        return await db.plans.find({}).sort("monthly_paise", 1).to_list(200)

    async def insert_plan(self, doc: dict) -> None:
        await db.plans.insert_one(doc)  # DuplicateKeyError on a taken name

    async def update_plan(self, plan_id: str, fields: dict) -> Optional[dict]:
        return await db.plans.find_one_and_update({"_id": plan_id}, {"$set": fields}, return_document=ReturnDocument.AFTER)

    async def tenants_on_plan(self, plan_id: str) -> int:
        return await db.tenants.count_documents({"plan_id": plan_id})

    async def update_tenant(self, tenant_id: str, set_: dict, unset: Optional[list] = None) -> Optional[dict]:
        ops: dict = {"$set": {**set_, "updated_at": utcnow()}}
        if unset:
            ops["$unset"] = {k: "" for k in unset}
        return await db.tenants.find_one_and_update({"_id": tenant_id}, ops, return_document=ReturnDocument.AFTER)

    async def push_charge(self, tenant_id: str, charge: dict) -> Optional[dict]:
        return await db.tenants.find_one_and_update({"_id": tenant_id}, {"$push": {"extra_charges": charge}},
                                                    return_document=ReturnDocument.AFTER)

    async def pull_charge(self, tenant_id: str, charge_id: str) -> Optional[dict]:
        return await db.tenants.find_one_and_update({"_id": tenant_id, "extra_charges.id": charge_id},
                                                    {"$pull": {"extra_charges": {"id": charge_id}}}, return_document=ReturnDocument.AFTER)

    async def tenant_users(self, tenant_id: str) -> list[dict]:
        return await db.users.find({"tenant_id": tenant_id}, {"password_hash": 0}).sort("created_at", 1).to_list(500)

    async def tenant_counts(self, tenant_id: str, since) -> dict:
        q = {"tenant_id": tenant_id}
        return {"tables": await db.tables.count_documents(q), "staff": await db.users.count_documents(q),
                "counters": await db.counters.count_documents(q), "menu_items": await db.menu_items.count_documents(q),
                "orders_30d": await db.orders.count_documents({**q, "created_at": {"$gte": since}})}

    async def tenant_history(self, tenant_id: str, events: list[str], limit: int = 50) -> list[dict]:
        return await db.audit_logs.find({"tenant_id": tenant_id, "event": {"$in": events}}).sort("created_at", -1).to_list(limit)

    async def set_suspended(self, tenant_id: str, suspended: bool) -> Optional[dict]:
        r = await db.tenants.update_one({"_id": tenant_id}, {"$set": {"suspended": suspended}})
        if r.matched_count == 0:
            return None
        return await self.get_tenant(tenant_id)

    async def audit(self, event: str, target_tenant_id: str, meta: Optional[dict] = None) -> None:
        await db.audit_logs.insert_one(
            {
                "event": event,
                "actor_id": self.p.user_id,
                "actor_email": self.p.email,
                "tenant_id": target_tenant_id,
                "meta": meta or {},
                "created_at": utcnow(),
            }
        )
