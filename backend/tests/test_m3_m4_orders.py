"""Milestones 3-4: public QR menu and ordering (CUS-*), table sessions, idempotency, server-side pricing,
per-counter tickets and status flow (ORD-*), billing order view, live events, tenant isolation."""
import asyncio
import random
import uuid
from datetime import timedelta

import pytest
from pymongo.errors import DuplicateKeyError

from app_core import ratelimit as public_limits
from app_core.config import settings
from app_core.db import db
from app_core.live import Broker, visible_to
from app_core.models import Principal, Role, utcnow
from app_core.orders import NOT_FOUND
from tests.conftest import bearer, login_as


# ---------------- helpers ----------------
async def tenant(slug):
    return await db.tenants.find_one({"slug": slug})


async def fresh_table(http, slug="spice-route", h=None):
    """A new table so tests never share a session."""
    h = h or bearer(await login_as(http, "admin", slug))
    while True:
        r = await http.post("/api/tables", headers=h, json={"number": random.randint(100, 9999)})
        if r.status_code == 201:
            break
    t = await db.tables.find_one({"_id": r.json()["id"]})
    return {"slug": slug, "t": t["qr_token"]}, t


async def item_ids(slug, *names):
    tid = (await tenant(slug))["_id"]
    docs = {d["name"]: d async for d in db.menu_items.find({"tenant_id": tid, "name": {"$in": list(names)}})}
    return [docs[n] for n in names]


def key():
    return uuid.uuid4().hex


HERE = {"spice-route": (12.9716, 77.5946), "pasta-lane": (19.0760, 72.8777)}
DEVICES: dict[str, str] = {}  # table token -> device token of "the phone" used by default in these tests


async def place(http, params, items, k=None, device="default", **extra):
    """Place an order from one phone at the restaurant (inside the geofence)."""
    lat, lng = HERE.get(params["slug"], (0.0, 0.0))
    body = {"idempotency_key": k or key(), "items": items, "name": "Diner", "location": {"latitude": lat, "longitude": lng, "accuracy_m": 15}, **extra}
    token = DEVICES.get(params["t"]) if device == "default" else device
    r = await http.post("/api/public/orders", params=params, json=body, headers={"X-Device-Token": token} if token else {})
    if device == "default" and r.status_code in (200, 201):
        DEVICES[params["t"]] = r.json()["device_token"]
    return r


def dev(params):
    return {"X-Device-Token": DEVICES.get(params["t"], "")}


# ---------------- M2 follow-up: generic, rate-limited resolve ----------------
async def test_resolve_and_public_endpoints_return_one_generic_not_found(http):
    params, table = await fresh_table(http)
    b_tok = (await db.tables.find_one({"tenant_id": (await tenant("pasta-lane"))["_id"]}))["qr_token"]
    admin = bearer(await login_as(http, "admin", "spice-route"))
    bad = [{"slug": "spice-route", "t": "x" * 24}, {"slug": "no-such-place", "t": params["t"]},
           {"slug": "spice-route", "t": b_tok}]  # TC-TBL-07: Tenant B token under Tenant A's slug
    old = params["t"]
    await http.post(f"/api/tables/{table['_id']}/rotate-token", headers=admin)
    bad.append({"slug": "spice-route", "t": old})  # rotated
    new = (await db.tables.find_one({"_id": table["_id"]}))["qr_token"]
    await http.patch(f"/api/tables/{table['_id']}", headers=admin, json={"active": False})
    bad.append({"slug": "spice-route", "t": new})  # inactive
    for p in bad:
        public_limits.reset()  # this test makes more failed lookups than the strict per-IP budget allows
        for path in ("/api/public/resolve", "/api/public/menu", "/api/public/orders", "/api/public/session"):
            r = await http.get(path, params=p)
            assert r.status_code == 404 and r.json() == {"detail": NOT_FOUND}, (path, p)
        r = await place(http, p, [{"item_id": "x", "qty": 1}])
        assert r.status_code == 404 and r.json() == {"detail": NOT_FOUND}

    p2, _ = await fresh_table(http, "pasta-lane")
    assert (await http.get("/api/public/resolve", params=p2)).status_code == 200
    await db.tenants.update_one({"slug": "pasta-lane"}, {"$set": {"suspended": True}})
    try:
        for path in ("/api/public/resolve", "/api/public/menu", "/api/public/orders"):
            r = await http.get(path, params=p2)
            assert r.status_code == 404 and r.json() == {"detail": NOT_FOUND}
    finally:
        await db.tenants.update_one({"slug": "pasta-lane"}, {"$set": {"suspended": False}})


async def test_invalid_tokens_strictly_limited_per_ip(http):
    """Guessing tokens hits the strict per-IP budget; then that IP gets 429 on public endpoints."""
    limit = int(settings.invalid_token_rate_limit.split("/")[0])
    codes = [(await http.get("/api/public/resolve", params={"slug": "spice-route", "t": f"guess{i:019d}"})).status_code
             for i in range(limit + 1)]
    assert codes[:limit] == [404] * limit and codes[-1] == 429


async def test_invalid_budget_blocks_only_the_lookup_endpoint_never_orders(http):
    limit = int(settings.invalid_token_rate_limit.split("/")[0])
    params, _ = await fresh_table(http)
    for i in range(limit + 1):
        await http.get("/api/public/resolve", params={"slug": "spice-route", "t": f"guess{i:019d}"})
    assert (await http.get("/api/public/resolve", params=params)).status_code == 429  # lookup endpoint: blocked
    assert (await http.get("/api/public/menu", params=params)).status_code == 200
    assert (await http.get("/api/public/session", params=params)).status_code == 200
    [naan] = await item_ids("spice-route", "Butter Naan")
    assert (await place(http, params, [{"item_id": naan["_id"], "qty": 1}])).status_code == 201
    assert (await http.get("/api/public/orders", params=params, headers=dev(params))).status_code == 200


async def test_valid_table_reads_limited_per_table_and_ip(http):
    limit = int(settings.public_rate_limit.split("/")[0])
    params, _ = await fresh_table(http)
    other, _ = await fresh_table(http)
    codes = [(await http.get("/api/public/resolve", params=params)).status_code for _ in range(limit + 1)]
    assert codes[:limit] == [200] * limit and codes[-1] == 429
    assert (await http.get("/api/public/resolve", params=other)).status_code == 200  # another table: own bucket


async def test_twenty_sessions_from_one_ip_can_all_order(http):
    """One restaurant Wi-Fi (one IP), 20 tables, 2 orders each = 40 orders: more than one IP bucket would allow."""
    order_limit = int(settings.order_rate_limit.split("/")[0])
    admin = bearer(await login_as(http, "admin", "spice-route"))
    tables = [(await fresh_table(http, h=admin))[0] for _ in range(20)]
    [naan] = await item_ids("spice-route", "Butter Naan")
    codes = [(await place(http, p, [{"item_id": naan["_id"], "qty": 1}])).status_code for p in tables for _ in range(2)]
    assert len(codes) > order_limit and codes == [201] * 40
    tid = (await tenant("spice-route"))["_id"]
    ids = [(await db.tables.find_one({"qr_token": p["t"]}))["_id"] for p in tables]
    assert await db.table_sessions.count_documents({"tenant_id": tid, "table_id": {"$in": ids}, "status": "open"}) == 20
    one = tables[0]  # but one table+IP still has a ceiling
    codes = [(await place(http, one, [{"item_id": naan["_id"], "qty": 1}])).status_code for _ in range(order_limit)]
    assert codes[-1] == 429


# ---------------- CUS: public menu ----------------
async def test_public_menu_has_branding_table_items_and_nothing_internal(http):
    params, table = await fresh_table(http)
    r = await http.get("/api/public/menu", params=params)
    assert r.status_code == 200
    m = r.json()
    assert m["restaurant"]["name"] == "Spice Route" and m["restaurant"]["primary_color"] and m["restaurant"]["logo_url"]
    assert m["table"]["number"] == table["number"] and len(m["items"]) >= 20 and m["categories"]
    paneer = next(i for i in m["items"] if i["name"] == "Paneer Tikka")
    assert (paneer["price_paise"], paneer["price_with_tax_paise"]) == (28000, 29400)
    text = r.text
    for secret in ("tenant_id", "counter_id", "qr_token", "suspended", "payment_mode"):
        assert secret not in text


# ---------------- pricing, idempotency, sessions ----------------
async def test_server_ignores_client_prices(http):
    params, _ = await fresh_table(http)
    paneer, soda = await item_ids("spice-route", "Paneer Tikka", "Fresh Lime Soda")
    r = await place(http, params, [
        {"item_id": paneer["_id"], "qty": 3, "note": "less spicy", "price_paise": 1, "tax_rate": 0, "total_paise": 1},
        {"item_id": soda["_id"], "qty": 2, "price_paise": 1},
    ], total_paise=100, subtotal_paise=100)
    assert r.status_code == 201, r.text
    o = r.json()
    # 3 x 280.00 + 5% = 882.00; 2 x 110.00 + 18% = 259.60
    assert [ln["total_paise"] for ln in o["lines"]] == [88200, 25960]
    assert (o["subtotal_paise"], o["tax_paise"], o["total_paise"]) == (84000 + 22000, 4200 + 3960, 88200 + 25960)
    assert o["lines"][0]["note"] == "less spicy" and o["status"] == "new"
    stored = await db.orders.find_one({"_id": o["id"]})
    assert stored["total_paise"] == 114160 and all(type(ln["total_paise"]) is int for ln in stored["lines"])


async def test_invalid_order_input_rejected(http):
    params, _ = await fresh_table(http)
    [paneer] = await item_ids("spice-route", "Paneer Tikka")
    for items in ([], [{"item_id": paneer["_id"], "qty": 0}], [{"item_id": paneer["_id"], "qty": 21}],
                  [{"item_id": paneer["_id"], "qty": 1.5}], [{"item_id": paneer["_id"], "qty": 1, "note": "x" * 141}]):
        assert (await place(http, params, items)).status_code == 422, items
    assert (await place(http, params, [{"item_id": "missing", "qty": 1}])).status_code == 422
    assert (await http.post("/api/public/orders", params=params, json={"idempotency_key": "short", "items": [{"item_id": paneer["_id"], "qty": 1}]})).status_code == 422
    await db.menu_items.update_one({"_id": paneer["_id"]}, {"$set": {"available": False}})
    try:
        r = await place(http, params, [{"item_id": paneer["_id"], "qty": 1}])
        assert r.status_code == 409 and "Paneer Tikka" in r.json()["detail"]
    finally:
        await db.menu_items.update_one({"_id": paneer["_id"]}, {"$set": {"available": True}})
    assert await db.orders.count_documents({"table_number": _["number"], "tenant_id": _["tenant_id"]}) == 0


async def test_idempotent_order_sequential_and_conflicting_reuse(http):
    params, _ = await fresh_table(http)
    [naan] = await item_ids("spice-route", "Butter Naan")
    k = key()
    first = await place(http, params, [{"item_id": naan["_id"], "qty": 2}], k)
    again = await place(http, params, [{"item_id": naan["_id"], "qty": 2}], k)
    assert (first.status_code, again.status_code) == (201, 200) and first.json()["id"] == again.json()["id"]
    assert (await place(http, params, [{"item_id": naan["_id"], "qty": 5}], k)).status_code == 409
    tid = (await tenant("spice-route"))["_id"]
    assert await db.orders.count_documents({"tenant_id": tid, "idempotency_key": k}) == 1


async def test_idempotent_order_parallel_requests_create_exactly_one(http):
    params, _ = await fresh_table(http)
    paneer, soda = await item_ids("spice-route", "Paneer Tikka", "Masala Chaas")
    tid = (await tenant("spice-route"))["_id"]
    before = (await db.sequences.find_one({"_id": f"{tid}:order"}))["seq"]
    k, items = key(), [{"item_id": paneer["_id"], "qty": 1}, {"item_id": soda["_id"], "qty": 1}]
    rs = await asyncio.gather(*[place(http, params, items, k) for _ in range(10)])
    assert sorted(r.status_code for r in rs) == [200] * 9 + [201]
    assert len({r.json()["id"] for r in rs}) == 1
    order = rs[0].json()
    assert await db.orders.count_documents({"tenant_id": tid, "idempotency_key": k}) == 1
    assert await db.tickets.count_documents({"tenant_id": tid, "order_id": order["id"]}) == 2
    assert await db.idempotency_keys.count_documents({"tenant_id": tid, "key": k}) == 1
    # no order numbers were burned by the 9 duplicates
    assert (await db.sequences.find_one({"_id": f"{tid}:order"}))["seq"] == before + 1 == order["number"]


async def test_parallel_orders_share_one_open_session_with_sequential_numbers(http):
    params, table = await fresh_table(http)
    [naan] = await item_ids("spice-route", "Garlic Naan")
    line = [{"item_id": naan["_id"], "qty": 1}]
    rs = await asyncio.gather(*[place(http, params, line, device=None) for _ in range(8)])  # 8 new phones at once
    # D-29: the first released phone becomes HOST; phones that lose that race are told to join first.
    # They are refused before a number is taken, so refusals leave no gaps.
    ok = [r for r in rs if r.status_code == 201]
    refused = [r for r in rs if r.status_code != 201]
    assert ok and all(r.status_code == 403 and r.json()["detail"]["code"] == "join_required" for r in refused)
    member_phone = ok[0].json()["device_token"]  # an approved member of the session
    retry = await asyncio.gather(*[place(http, params, line, device=member_phone) for _ in refused])
    assert all(r.status_code == 201 for r in retry)
    nums = sorted(r.json()["number"] for r in ok + list(retry))
    assert nums == list(range(nums[0], nums[0] + 8))  # sequential, no gaps, no duplicates
    sessions = await db.table_sessions.find({"table_id": table["_id"]}).to_list(10)
    assert len(sessions) == 1 and sessions[0]["status"] == "open"
    assert {o["session_id"] async for o in db.orders.find({"table_id": table["_id"]})} == {sessions[0]["_id"]}


async def test_tc_ord_07_hundred_concurrent_orders_get_unique_sequential_numbers_per_tenant(http):
    """TC-ORD-07: 100 orders across concurrent requests (10 tables x 10), while another tenant orders at the
    same time. Order and ticket numbers are unique, and order numbers have no gaps, per tenant."""
    [naan] = await item_ids("spice-route", "Garlic Naan")
    [pasta] = await item_ids("pasta-lane", "Penne Pesto")
    ha, hb = bearer(await login_as(http, "admin", "spice-route")), bearer(await login_as(http, "admin", "pasta-lane"))
    a_tables = [await fresh_table(http, h=ha) for _ in range(10)]
    b_tables = [await fresh_table(http, "pasta-lane", h=hb) for _ in range(2)]
    for params, _ in a_tables + b_tables:  # one order per table first, so each table has a phone in its session
        first = [{"item_id": (naan if params["slug"] == "spice-route" else pasta)["_id"], "qty": 1}]
        assert (await place(http, params, first)).status_code == 201
    a_calls = [place(http, p, [{"item_id": naan["_id"], "qty": 1}]) for p, _ in a_tables for _ in range(10)]
    b_calls = [place(http, p, [{"item_id": pasta["_id"], "qty": 1}]) for p, _ in b_tables for _ in range(10)]
    rs = await asyncio.gather(*a_calls, *b_calls)
    assert [r.status_code for r in rs] == [201] * 120
    for slug, got in (("spice-route", rs[:100]), ("pasta-lane", rs[100:])):
        nums = sorted(r.json()["number"] for r in got)
        assert nums == list(range(nums[0], nums[0] + len(got))), slug  # unique, sequential, no gaps
        tickets = [t["number"] for r in got for t in r.json()["tickets"]]
        assert len(tickets) == len(set(tickets)), slug
        tid = (await tenant(slug))["_id"]
        assert await db.orders.count_documents({"tenant_id": tid, "number": {"$in": nums}}) == len(got)


async def test_unique_indexes_one_open_session_idempotency_key_and_numbers(http):
    params, table = await fresh_table(http)
    [naan] = await item_ids("spice-route", "Butter Naan")
    o = (await place(http, params, [{"item_id": naan["_id"], "qty": 1}])).json()
    tid = table["tenant_id"]
    open_doc = {"tenant_id": tid, "table_id": table["_id"], "status": "open"}
    with pytest.raises(DuplicateKeyError):
        await db.table_sessions.insert_one({"_id": key(), **open_doc})
    junk = {"_id": key(), **open_doc, "status": "expired"}
    await db.table_sessions.insert_one(junk)  # non-open: allowed
    await db.table_sessions.delete_one({"_id": junk["_id"]})
    stored = await db.orders.find_one({"_id": o["id"]})
    with pytest.raises(DuplicateKeyError):
        await db.idempotency_keys.insert_one({"_id": key(), "tenant_id": tid, "key": stored["idempotency_key"]})
    with pytest.raises(DuplicateKeyError):
        await db.orders.insert_one({"_id": key(), "tenant_id": tid, "idempotency_key": key(), "number": o["number"]})
    with pytest.raises(DuplicateKeyError):
        await db.tickets.insert_one({"_id": key(), "tenant_id": tid, "number": o["tickets"][0]["number"]})
    other = (await tenant("pasta-lane"))["_id"]  # the same key/number in another tenant is fine
    await db.idempotency_keys.insert_one({"_id": key(), "tenant_id": other, "key": stored["idempotency_key"]})


async def test_session_expiry_is_configurable_flagged_to_billing_and_never_dropped(http):
    owner = bearer(await login_as(http, "owner", "spice-route"))
    billing = bearer(await login_as(http, "billing", "spice-route"))
    assert (await http.get("/api/ordering-settings", headers=billing)).json()["session_expiry_minutes"] in (300, 120)
    assert (await http.put("/api/ordering-settings", headers=owner, json={"session_expiry_minutes": 10})).status_code == 422
    assert (await http.put("/api/ordering-settings", headers=billing, json={"session_expiry_minutes": 120})).status_code == 403
    assert (await http.put("/api/ordering-settings", headers=owner, json={"session_expiry_minutes": 120})).json()["session_expiry_minutes"] == 120
    params, table = await fresh_table(http)
    [naan] = await item_ids("spice-route", "Butter Naan")
    first = (await place(http, params, [{"item_id": naan["_id"], "qty": 1}])).json()
    s1 = await db.table_sessions.find_one({"table_id": table["_id"]})
    assert s1["expires_at"] - s1["opened_at"] == timedelta(minutes=120)
    await http.put("/api/ordering-settings", headers=owner, json={"session_expiry_minutes": 300})

    await db.table_sessions.update_one({"_id": s1["_id"]}, {"$set": {"expires_at": utcnow() - timedelta(minutes=1)}})
    live = {s["id"]: s for s in (await http.get("/api/orders/live", headers=billing)).json()}
    assert live[s1["_id"]]["expired"] is True and live[s1["_id"]]["status"] == "expired"
    assert live[s1["_id"]]["orders"][0]["id"] == first["id"] and live[s1["_id"]]["total_paise"] == first["total_paise"]
    cust = (await http.get("/api/public/orders", params=params)).json()
    assert cust["session_open"] is False and cust["orders"] == []
    second = (await place(http, params, [{"item_id": naan["_id"], "qty": 2}])).json()
    sessions = {s["_id"]: s async for s in db.table_sessions.find({"table_id": table["_id"]})}
    assert len(sessions) == 2 and sessions[s1["_id"]]["status"] == "expired"  # kept for billing
    assert await db.orders.count_documents({"_id": first["id"]}) == 1
    assert (await db.orders.find_one({"_id": second["id"]}))["session_id"] != s1["_id"]


async def test_customer_status_page_and_reorder_on_same_session(http):
    params, _ = await fresh_table(http)
    paneer, cola = await item_ids("spice-route", "Paneer Tikka", "Cola (330 ml)")
    a = (await place(http, params, [{"item_id": paneer["_id"], "qty": 1}])).json()
    b = (await place(http, params, [{"item_id": cola["_id"], "qty": 2, "note": "no ice"}])).json()
    counter = bearer(await login_as(http, "counter1", "spice-route"))  # Indian counter
    await http.patch(f"/api/tickets/{a['tickets'][0]['id']}", headers=counter, json={"status": "preparing"})
    r = (await http.get("/api/public/orders", params=params, headers=dev(params))).json()
    assert r["session_open"] and [o["id"] for o in r["orders"]] == [a["id"], b["id"]]
    assert r["orders"][0]["status"] == "preparing" and r["orders"][0]["tickets"][0]["counter_name"] == "Indian"
    assert r["session_total_paise"] == a["total_paise"] + b["total_paise"]
    assert "idempotency_key" not in str(r) and "tenant_id" not in str(r)


# ---------------- ORD: per-counter tickets and status flow ----------------
async def test_order_splits_into_one_ticket_per_counter_with_only_its_items(http):
    params, _ = await fresh_table(http)
    items = await item_ids("spice-route", "Paneer Tikka", "Bruschetta", "Butter Naan", "Virgin Mojito", "Tiramisu")
    o = (await place(http, params, [{"item_id": i["_id"], "qty": 1} for i in items])).json()
    by_counter = {t["counter_name"]: sorted(ln["name"] for ln in t["lines"]) for t in o["tickets"]}
    assert by_counter == {"Indian": ["Butter Naan", "Paneer Tikka"], "Italian": ["Bruschetta", "Tiramisu"], "Bar": ["Virgin Mojito"]}
    assert len({t["number"] for t in o["tickets"]}) == 3

    c1 = bearer(await login_as(http, "counter1", "spice-route"))
    c2 = bearer(await login_as(http, "counter2", "spice-route"))
    mine = (await http.get("/api/tickets", headers=c1)).json()
    assert mine and {t["counter_name"] for t in mine} == {"Indian"}
    assert {t["counter_name"] for t in (await http.get("/api/tickets", headers=c2)).json()} == {"Italian"}
    bar = next(t for t in o["tickets"] if t["counter_name"] == "Bar")
    assert (await http.patch(f"/api/tickets/{bar['id']}", headers=c1, json={"status": "preparing"})).status_code == 404
    bar_counter = (await db.tickets.find_one({"_id": bar["id"]}))["counter_id"]
    assert (await http.get("/api/tickets", headers=c1, params={"counter_id": bar_counter})).json() == []
    admin = bearer(await login_as(http, "admin", "spice-route"))
    assert {t["counter_name"] for t in (await http.get("/api/tickets", headers=admin)).json()} >= {"Indian", "Italian", "Bar"}


async def test_ticket_flow_only_allows_valid_transitions(http):
    params, _ = await fresh_table(http)
    [paneer] = await item_ids("spice-route", "Paneer Tikka")
    o = (await place(http, params, [{"item_id": paneer["_id"], "qty": 1}])).json()
    tid = o["tickets"][0]["id"]
    h = bearer(await login_as(http, "counter1", "spice-route"))
    patch = lambda s: http.patch(f"/api/tickets/{tid}", headers=h, json={"status": s})  # noqa: E731
    for bad in ("ready", "served", "new"):
        assert (await patch(bad)).status_code == 409
    assert (await patch("cooking")).status_code == 422
    assert (await patch("preparing")).json()["status"] == "preparing"
    for bad in ("preparing", "new", "served"):
        assert (await patch(bad)).status_code == 409
    assert (await patch("ready")).status_code == 200
    assert (await patch("served")).status_code == 200
    for bad in ("new", "preparing", "ready", "served"):
        assert (await patch(bad)).status_code == 409
    # two staff racing on the same transition: exactly one wins
    o2 = (await place(http, params, [{"item_id": paneer["_id"], "qty": 1}])).json()
    t2 = o2["tickets"][0]["id"]
    rs = await asyncio.gather(*[http.patch(f"/api/tickets/{t2}", headers=h, json={"status": "preparing"}) for _ in range(5)])
    assert sorted(r.status_code for r in rs) == [200] + [409] * 4


async def test_billing_view_lists_unbilled_sessions_and_roles(http):
    billing = bearer(await login_as(http, "billing", "spice-route"))
    sessions = (await http.get("/api/orders/live", headers=billing)).json()
    assert sessions and all(s["orders"] for s in sessions)
    counter = bearer(await login_as(http, "counter1", "spice-route"))
    assert (await http.get("/api/orders/live", headers=counter)).status_code == 403
    assert (await http.get("/api/live/stream")).status_code == 401


async def test_seed_has_open_sessions_with_mixed_statuses_and_an_expired_one(http):
    tid = (await tenant("spice-route"))["_id"]
    statuses = {t["status"] async for t in db.tickets.find({"tenant_id": tid})}
    assert statuses >= {"new", "preparing", "ready", "served"}
    billing = bearer(await login_as(http, "billing", "spice-route"))
    sessions = (await http.get("/api/orders/live", headers=billing)).json()
    assert any(s["expired"] for s in sessions) and any(not s["expired"] for s in sessions)


# ---------------- live events ----------------
async def test_broker_delivers_only_within_tenant_and_counter_staff_filter():
    broker = Broker()
    with broker.subscribe("A") as qa, broker.subscribe("B") as qb:
        broker.publish("A", {"type": "ticket_created", "counter_id": "c1"})
        assert qa.qsize() == 1 and qb.qsize() == 0
    staff = Principal(user_id="u", tenant_id="A", role=Role.COUNTER_STAFF, email="x@y.z", counter_ids=["c1"])
    assert visible_to(staff, {"counter_id": "c1"}) and not visible_to(staff, {"counter_id": "c2"})
    owner = staff.model_copy(update={"role": Role.OWNER})
    assert visible_to(owner, {"counter_id": "c2"})


# ---------------- tenant isolation on every new endpoint ----------------
async def test_tenant_a_cannot_read_or_change_tenant_b_orders_tickets_sessions(http):
    a_owner = bearer(await login_as(http, "owner", "spice-route"))
    a_counter = bearer(await login_as(http, "counter1", "spice-route"))
    b_params, _ = await fresh_table(http, "pasta-lane")
    b_items = await item_ids("pasta-lane", "Lasagne", "Espresso")
    b_order = (await place(http, b_params, [{"item_id": i["_id"], "qty": 1} for i in b_items])).json()
    b_ticket_ids = {t["id"] for t in b_order["tickets"]}
    b_tid = (await tenant("pasta-lane"))["_id"]

    for h in (a_owner, a_counter):
        listed = {t["id"] for t in (await http.get("/api/tickets", headers=h)).json()}
        assert not listed & b_ticket_ids
        for tid in b_ticket_ids:
            assert (await http.patch(f"/api/tickets/{tid}", headers=h, json={"status": "preparing"})).status_code == 404
    live = (await http.get("/api/orders/live", headers=a_owner)).json()
    b_sessions = {s["_id"] async for s in db.table_sessions.find({"tenant_id": b_tid})}
    assert b_sessions and not {s["id"] for s in live} & b_sessions
    assert b_order["id"] not in str(live)
    assert await db.tickets.count_documents({"_id": {"$in": list(b_ticket_ids)}, "status": "new"}) == 2

    # Tenant A's table cannot order Tenant B's menu items, and B's token doesn't work under A's slug.
    a_params, _ = await fresh_table(http)
    r = await place(http, a_params, [{"item_id": b_items[0]["_id"], "qty": 1}])
    assert r.status_code == 422
    assert (await place(http, {"slug": "spice-route", "t": b_params["t"]}, [{"item_id": b_items[0]["_id"], "qty": 1}])).status_code == 404
    # Customer status only shows that table's session.
    a_orders = (await http.get("/api/public/orders", params=a_params)).json()["orders"]
    assert a_orders == []
    # Settings are per tenant.
    await http.put("/api/ordering-settings", headers=a_owner, json={"session_expiry_minutes": 300})
    b_owner = bearer(await login_as(http, "owner", "pasta-lane"))
    await http.put("/api/ordering-settings", headers=b_owner, json={"session_expiry_minutes": 240})
    assert (await http.get("/api/ordering-settings", headers=a_owner)).json()["session_expiry_minutes"] == 300
    await http.put("/api/ordering-settings", headers=b_owner, json={"session_expiry_minutes": 300})
    # Sequences are per tenant: B's order numbers don't advance A's.
    assert await db.sequences.count_documents({"_id": {"$regex": f"^{b_tid}:"}, "tenant_id": b_tid}) == 3  # order, ticket, bill
