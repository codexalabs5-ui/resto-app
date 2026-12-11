"""Milestone 1 seed script.

Creates:
- 1 platform super-admin (tenant_id=null)
- Tenant "Spice Route" (BOTH) with owner/admin/billing/2 counter staff
- Tenant "Pasta Lane" (PAY_LATER_ONLY) with owner/admin/billing/2 counter staff

Prints the demo logins at the end.

Later milestones will extend this to seed counters, tables, menu, sessions,
orders, tickets and completed bills. Milestone 1 keeps seed minimal and additive.

Run: `python -m app_core.seed` from /app/backend
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from .auth import hash_password
from .config import settings
from .db import client, db, init_indexes
from .seed_catalog import seed_catalog
from .seed_orders import seed_bills, seed_orders, seed_payments
from .themes import install_builtin_themes
from .models import PaymentMode, Role, new_id, utcnow


TENANTS = [
    {
        "slug": "spice-route",
        "name": "Spice Route",
        "vertical": "restaurant",
        "payment_mode": PaymentMode.BOTH.value,
        "primary_color": "#D35400",
        "theme_preset": "terracotta",
        "logo_url": None,
    },
    {
        "slug": "pasta-lane",
        "name": "Pasta Lane",
        "vertical": "restaurant",
        "payment_mode": PaymentMode.PAY_LATER_ONLY.value,
        "primary_color": "#2C7A4D",
        "theme_preset": "forest",
        "logo_url": None,
    },
]

ROLE_PASSWORDS = {
    Role.OWNER: "Owner123!",
    Role.ADMIN: "Admin123!",
    Role.BILLING: "Billing123!",
    Role.COUNTER_STAFF: "Counter123!",
}


async def _upsert_tenant(doc: dict) -> dict:
    existing = await db.tenants.find_one({"slug": doc["slug"]})
    if existing:
        return existing
    doc = {**doc, "_id": new_id(), "suspended": False, "created_at": utcnow()}
    await db.tenants.insert_one(doc)
    return doc


async def _upsert_user(
    *,
    tenant_id: str | None,
    email: str,
    password: str,
    role: Role,
    name: str,
    counter_ids: list[str] | None = None,
) -> None:
    email_lower = email.strip().lower()
    existing = await db.users.find_one({"tenant_id": tenant_id, "email_lower": email_lower})
    if existing:
        return
    await db.users.insert_one(
        {
            "_id": new_id(),
            "tenant_id": tenant_id,
            "email": email,
            "email_lower": email_lower,
            "password_hash": hash_password(password),
            "role": role.value,
            "name": name,
            "counter_ids": counter_ids or [],
            "disabled": False,
            "created_at": utcnow(),
        }
    )


async def seed() -> None:
    if settings.app_env == "production":
        raise RuntimeError("The demo seed (accounts with known passwords) is for development only.")
    await init_indexes()
    await install_builtin_themes()

    # Platform super-admin
    await _upsert_user(
        tenant_id=None,
        email="superadmin@platform.example.com",
        password="Super123!",
        role=Role.PLATFORM_SUPER_ADMIN,
        name="Platform Super Admin",
    )

    created: list[tuple[dict, str]] = []
    qr_urls: dict[str, list[str]] = {}
    for t in TENANTS:
        tenant = await _upsert_tenant(t)
        slug = tenant["slug"]
        tid = tenant["_id"]
        await _upsert_user(
            tenant_id=tid, email=f"owner@{slug}.example.com", password=ROLE_PASSWORDS[Role.OWNER],
            role=Role.OWNER, name=f"{tenant['name']} Owner",
        )
        await _upsert_user(
            tenant_id=tid, email=f"admin@{slug}.example.com", password=ROLE_PASSWORDS[Role.ADMIN],
            role=Role.ADMIN, name=f"{tenant['name']} Admin",
        )
        await _upsert_user(
            tenant_id=tid, email=f"billing@{slug}.example.com", password=ROLE_PASSWORDS[Role.BILLING],
            role=Role.BILLING, name=f"{tenant['name']} Billing",
        )
        await _upsert_user(
            tenant_id=tid, email=f"counter1@{slug}.example.com",
            password=ROLE_PASSWORDS[Role.COUNTER_STAFF],
            role=Role.COUNTER_STAFF, name=f"{tenant['name']} Counter 1",
        )
        await _upsert_user(
            tenant_id=tid, email=f"counter2@{slug}.example.com",
            password=ROLE_PASSWORDS[Role.COUNTER_STAFF],
            role=Role.COUNTER_STAFF, name=f"{tenant['name']} Counter 2",
        )
        tenant = await db.tenants.find_one({"_id": tid})
        qr_urls[slug] = await seed_catalog(tenant)
        await seed_orders(await db.tenants.find_one({"_id": tid}))
        await seed_bills(await db.tenants.find_one({"_id": tid}))
        await seed_payments(await db.tenants.find_one({"_id": tid}))
        created.append((tenant, slug))

    print("\n=== DEMO LOGINS (Milestone 1) ===")
    print(f"[PLATFORM] superadmin@platform.example.com / Super123!   (tenant_slug: <leave empty>)")
    for tenant, slug in created:
        print(f"\nTenant: {tenant['name']}  (slug={slug}, payment_mode={tenant['payment_mode']})")
        print(f"  owner@{slug}.example.com       / Owner123!     role=owner")
        print(f"  admin@{slug}.example.com       / Admin123!     role=admin")
        print(f"  billing@{slug}.example.com     / Billing123!   role=billing")
        print(f"  counter1@{slug}.example.com    / Counter123!   role=counter_staff")
        print(f"  counter2@{slug}.example.com    / Counter123!   role=counter_staff")
        print("  Customer QR URLs:")
        for u in qr_urls[slug]:
            print(f"    {u}")


async def _run() -> None:
    try:
        await seed()
    finally:
        await client.close()


def main():
    asyncio.run(_run())


if __name__ == "__main__":
    main()
