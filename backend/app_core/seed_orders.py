"""Milestones 3-4 seed: open table sessions with orders whose tickets are in different statuses,
plus one expired (unbilled) session, and one table with a host and a pending guest (CUS-10).
Uses the real ordering code, so prices, splits, presence and membership match production.
Runs only when the tenant has no orders yet.
"""
from datetime import timedelta
from uuid import uuid4

from . import presence as P
from .billing import add_payment, complete_session
from .models import utcnow
from .models_orders import LocationIn, PublicOrderIn
from .orders import open_session, place_order
from .payment_provider import get_provider
from .payments import handle_webhook
from .repository import TenantRepo
from .themes import grant

# Restaurant location for the presence check (TEN-07); seeded orders are placed from inside the geofence.
LOCATION = {"spice-route": (12.9716, 77.5946), "pasta-lane": (19.0760, 72.8777)}
# table number -> orders; each order is (host name, [(item name, qty, note)], statuses per counter).
SCRIPT = {
    "spice-route": [
        (1, "Asha", [("Paneer Tikka", 2, "Less spicy"), ("Butter Naan", 4, ""), ("Masala Chaas", 2, "")], {"Indian": "preparing", "Bar": "ready"}),
        (1, "Asha", [("Gulab Jamun", 2, ""), ("Tiramisu", 1, "")], {}),
        (2, "Vikram", [("Margherita Pizza", 1, "Extra basil"), ("Fresh Lime Soda", 2, "Salted")], {"Italian": "served", "Bar": "served"}),
        (2, "Vikram", [("Penne Arrabbiata", 1, "")], {"Italian": "preparing"}),
        (3, "Meera", [("Butter Chicken", 1, ""), ("Garlic Naan", 2, ""), ("Cola (330 ml)", 1, "No ice")], {}),
        (4, "Sam", [("Dal Makhani", 1, ""), ("Tandoori Roti", 3, "")], {"Indian": "served"}),  # becomes the expired session
    ],
    "pasta-lane": [
        (1, "Luca", [("Spaghetti Carbonara", 1, ""), ("Margherita", 1, ""), ("Cappuccino", 2, "")], {"Kitchen": "preparing"}),
        (2, "Sofia", [("Garlic Bread", 1, ""), ("Lasagne", 1, ""), ("Italian Soda", 1, "")], {"Kitchen": "ready", "Bar": "served"}),
    ],
}
EXPIRED_TABLE = {"spice-route": 4}
PENDING_GUEST = {"spice-route": (3, "Ravi")}  # Table 3: host Meera, guest Ravi waiting (already escalated to staff)
FLOW = ("new", "preparing", "ready", "served")
SERVICE_CHARGE_BPS = {"spice-route": 500, "pasta-lane": 0}  # 5% service charge at Spice Route
# Completed + paid bills (Milestone 5): table -> payments.
PAID_TABLES = {"spice-route": {2: [("UPI", None)]}, "pasta-lane": {2: [("CASH", 50000), ("CARD", None)]}}


# Pay-first UPI (Milestone 6): table -> (name, items, pay?). Paid = released to counters via a signed webhook.
PAY_FIRST = {"spice-route": [(5, "Kabir", [("Butter Chicken", 1, ""), ("Garlic Naan", 2, "")], True),
                             (6, "Nisha", [("Paneer Tikka", 1, ""), ("Masala Chaas", 1, "")], False)]}
PREMIUM = {"spice-route": "saffron-gold"}  # premium theme entitled to Spice Route only


async def seed_payments(tenant: dict) -> None:
    repo = TenantRepo.for_customer(tenant["_id"])
    if tenant["slug"] in PREMIUM:
        await grant(repo, PREMIUM[tenant["slug"]], "seed")
    if tenant["slug"] not in PAY_FIRST or await repo.find_one("online_payments", {}):
        return
    lat, lng = LOCATION[tenant["slug"]]
    items = {i["name"]: i["_id"] for i in await repo.find("menu_items")}
    tables = {t["number"]: t for t in await repo.find("tables")}
    prov = get_provider()
    for number, name, lines, pay in PAY_FIRST[tenant["slug"]]:
        body = PublicOrderIn(idempotency_key=f"seed-{uuid4().hex}", name=name, pay_first=True,
                             location=LocationIn(latitude=lat, longitude=lng, accuracy_m=20),
                             items=[{"item_id": items[n], "qty": q, "note": note} for n, q, note in lines])
        order, _, _, _ = await place_order(repo, tenant, tables[number], body, None)
        if pay:
            p = await repo.get("online_payments", order["payment_id"])
            for raw, sig in await prov.simulate(p["provider_ref"], "success"):
                await handle_webhook(prov, raw, sig)


async def seed_bills(tenant: dict) -> None:
    repo = TenantRepo.for_customer(tenant["_id"])
    if tenant.get("service_charge_bps") is None:
        await repo.update_tenant({"service_charge_bps": SERVICE_CHARGE_BPS[tenant["slug"]]})
    if await repo.find_one("bills", {}):
        return
    for number, payments in PAID_TABLES[tenant["slug"]].items():
        s = await repo.find_one("table_sessions", {"table_number": number, "status": "open"})
        if not s:
            continue
        bill, _ = await complete_session(repo, s["_id"])
        for method, amount in payments:
            amount = amount or bill["balance_paise"]
            bill = await add_payment(repo, bill["_id"], method, amount, "seed")


async def seed_orders(tenant: dict) -> None:
    repo = TenantRepo.for_customer(tenant["_id"])
    lat, lng = LOCATION[tenant["slug"]]
    if tenant.get("latitude") is None:
        tenant = await repo.update_tenant({"latitude": lat, "longitude": lng, "presence_radius_m": P.DEFAULT_RADIUS_M,
                                           "presence_mode": P.DEFAULT_MODE})
    if await repo.find_one("orders", {}):
        return
    items = {i["name"]: i["_id"] for i in await repo.find("menu_items")}
    tables = {t["number"]: t for t in await repo.find("tables")}
    here = LocationIn(latitude=lat, longitude=lng, accuracy_m=20)
    devices: dict[int, str] = {}
    for number, name, lines, statuses in SCRIPT[tenant["slug"]]:
        body = PublicOrderIn(idempotency_key=f"seed-{uuid4().hex}", name=name, location=here,
                             items=[{"item_id": items[n], "qty": q, "note": note} for n, q, note in lines])
        order, _, _, devices[number] = await place_order(repo, tenant, tables[number], body, devices.get(number))
        for t in await repo.find("tickets", {"order_id": order["_id"]}):
            target = statuses.get(t["counter_name"], "new")
            now = utcnow()
            await repo.update("tickets", t["_id"], {"status": target, "updated_at": now,
                                                    **{f"{s}_at": now for s in FLOW[1:FLOW.index(target) + 1]}})
    if tenant["slug"] in PENDING_GUEST:
        number, guest = PENDING_GUEST[tenant["slug"]]
        s = await open_session(repo, tenant, tables[number])
        m, _ = await P.request_join(repo, s, None, guest)
        await repo.update("session_members", m["_id"], {"requested_at": utcnow() - timedelta(minutes=2)})
    if tenant["slug"] in EXPIRED_TABLE:
        s = await repo.find_one("table_sessions", {"table_number": EXPIRED_TABLE[tenant["slug"]], "status": "open"})
        past = utcnow() - timedelta(hours=6)
        await repo.update("table_sessions", s["_id"], {"opened_at": past, "expires_at": past + timedelta(hours=5)})
