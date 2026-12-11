"""Pre-M5 fixes, presence check (TC-PRS-*: CUS-09, TEN-07, ORD-08) and group tables (TC-GRP-*: CUS-10, CUS-11, ORD-09)."""
import asyncio
import io
import uuid
from datetime import timedelta

from PIL import Image

from app_core.db import db
from app_core.models import utcnow
from tests.conftest import bearer, login_as
from tests.test_m3_m4_orders import HERE, fresh_table, item_ids, tenant


def key():
    return uuid.uuid4().hex


def loc(slug="spice-route", north_m=0.0, acc=15):
    lat, lng = HERE[slug]
    return {"latitude": lat + north_m / 111_320, "longitude": lng, "accuracy_m": acc}


class Phone:
    """One customer device: keeps its device token like the browser does."""

    def __init__(self, http, params, name="Diner"):
        self.http, self.params, self.name, self.token = http, params, name, None

    @property
    def h(self):
        return {"X-Device-Token": self.token} if self.token else {}

    async def order(self, items, location="here", k=None, **extra):
        body = {"idempotency_key": k or key(), "items": items, "name": self.name, **extra}
        if location == "here":
            body["location"] = loc(self.params["slug"])
        elif location:
            body["location"] = location
        r = await self.http.post("/api/public/orders", params=self.params, json=body, headers=self.h)
        if r.status_code in (200, 201):
            self.token = r.json()["device_token"]
        return r

    async def join(self, **extra):
        r = await self.http.post("/api/public/join", params=self.params, json={"name": self.name, **extra}, headers=self.h)
        if r.status_code == 200 and r.json()["device_token"]:
            self.token = r.json()["device_token"]
        return r

    async def state(self):
        return (await self.http.get("/api/public/session", params=self.params, headers=self.h)).json()

    async def orders(self):
        return (await self.http.get("/api/public/orders", params=self.params, headers=self.h)).json()

    async def act(self, member_id, action):
        return await self.http.post(f"/api/public/members/{member_id}/{action}", params=self.params, headers=self.h)

    async def code(self, code):
        return await self.http.post("/api/public/join/code", params=self.params, json={"code": code}, headers=self.h)


async def naan():
    return [{"item_id": (await item_ids("spice-route", "Butter Naan"))[0]["_id"], "qty": 1}]


async def staff(http, role="billing", slug="spice-route"):
    return bearer(await login_as(http, role, slug))


async def table_with_host(http, slug="spice-route"):
    params, table = await fresh_table(http, slug)
    host = Phone(http, params, "Host")
    items = [{"item_id": (await item_ids(slug, "Lasagne" if slug == "pasta-lane" else "Butter Naan"))[0]["_id"], "qty": 1}]
    assert (await host.order(items)).status_code == 201
    return params, table, host, items


# ---------------- Part 1 ----------------
async def test_scan_after_expiry_starts_new_session_and_old_one_stays_for_billing(http):
    params, table, host, items = await table_with_host(http)
    old = await db.table_sessions.find_one({"table_id": table["_id"], "status": "open"})
    first = (await db.orders.find_one({"session_id": old["_id"]}))["_id"]
    await db.table_sessions.update_one({"_id": old["_id"]}, {"$set": {"expires_at": utcnow() - timedelta(minutes=1)}})
    st = await host.state()  # the scan
    assert st["session_open"] is False and st["me"] is None  # old device token belongs to the old session
    assert (await db.table_sessions.find_one({"_id": old["_id"]}))["status"] == "expired"
    billing = await staff(http)
    live = {s["id"]: s for s in (await http.get("/api/orders/live", headers=billing)).json()}
    assert live[old["_id"]]["expired"] and live[old["_id"]]["orders"][0]["id"] == first
    r = await host.order(items)  # old token ignored: it starts the NEW session as a new member
    assert r.status_code == 201
    new = await db.table_sessions.find_one({"table_id": table["_id"], "status": "open"})
    assert new["_id"] != old["_id"] and (await db.orders.find_one({"_id": r.json()["id"]}))["session_id"] == new["_id"]
    assert await db.orders.count_documents({"session_id": old["_id"]}) == 1


async def test_public_file_names_are_random_and_carry_no_ids(http):
    h = await staff(http, "admin")
    buf = io.BytesIO()
    Image.new("RGB", (8, 8)).save(buf, format="PNG")
    k = (await http.post("/api/uploads/images", headers=h, files={"file": ("x.png", buf.getvalue(), "image/png")})).json()["key"]
    tid = (await tenant("spice-route"))["_id"]
    assert "/" not in k and tid not in k and len(k.split(".")[0]) == 32
    params, _ = await fresh_table(http)
    menu = (await http.get("/api/public/menu", params=params)).text
    assert tid not in menu and "/api/files/t/" not in menu
    assert (await http.get(f"/api/files/{k}")).status_code == 200


# ---------------- Part 2: presence (TC-PRS) ----------------
async def test_prs_01_inside_radius_goes_straight_to_counters(http):
    params, _ = await fresh_table(http)
    r = await Phone(http, params).order(await naan(), location=loc(north_m=40, acc=30))
    o = r.json()
    assert r.status_code == 201 and o["state"] == "RELEASED" and len(o["tickets"]) == 1
    assert (await db.orders.find_one({"_id": o["id"]}))["presence"] == "GEO_VERIFIED"


async def test_prs_02_clearly_outside_is_rejected(http):
    params, table = await fresh_table(http)
    phone = Phone(http, params)
    k = key()
    r = await phone.order(await naan(), location=loc(north_m=2000, acc=50), k=k)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "outside" and "Spice Route" in r.json()["detail"]["message"]
    assert await db.orders.count_documents({"table_id": table["_id"]}) == 0
    assert (await phone.order(await naan(), k=k)).status_code == 201  # nothing was created; the key is reusable


async def test_prs_03_denied_or_poor_accuracy_awaits_staff_and_is_hidden_from_counters(http):
    for location in (None, loc(north_m=150, acc=400), loc(north_m=20, acc=200)):
        params, _ = await fresh_table(http)
        phone = Phone(http, params)
        o = (await phone.order(await naan(), location=location)).json()
        assert o["state"] == "AWAITING_CONFIRMATION" and o["tickets"] == []
        assert await db.tickets.count_documents({"order_id": o["id"]}) == 0
        mine = await phone.orders()
        assert mine["orders"][0]["state"] == "AWAITING_CONFIRMATION" and mine["session_total_paise"] == 0
    counter = await staff(http, "counter1")
    assert o["id"] not in str((await http.get("/api/tickets", headers=counter)).json())
    queue = (await http.get("/api/presence/queue", headers=await staff(http))).json()
    assert o["id"] in {q["id"] for q in queue["orders"]}


async def test_prs_04_staff_confirm_releases_exactly_once_even_on_double_click(http):
    params, _ = await fresh_table(http)
    phone = Phone(http, params)
    o = (await phone.order(await naan(), location=None)).json()
    h = await staff(http)
    rs = await asyncio.gather(*[http.post(f"/api/presence/orders/{o['id']}/confirm", headers=h) for _ in range(4)])
    assert all(r.status_code == 200 for r in rs) and sorted(r.json()["already_handled"] for r in rs) == [False, True, True, True]
    assert await db.tickets.count_documents({"order_id": o["id"]}) == 1
    stored = await db.orders.find_one({"_id": o["id"]})
    assert stored["state"] == "RELEASED" and stored["presence"] == "STAFF_CONFIRMED"
    assert await db.audit_logs.count_documents({"event": "order_presence_confirmed", "meta.order_id": o["id"]}) == 1
    # the device is now trusted for this session: next order skips the check
    assert (await phone.order(await naan(), location=None)).json()["state"] == "RELEASED"
    assert (await phone.state())["me"]["role"] == "HOST"


async def test_prs_05_reject_cancels_with_reason(http):
    params, _ = await fresh_table(http)
    phone = Phone(http, params)
    o = (await phone.order(await naan(), location=None)).json()
    h = await staff(http)
    assert (await http.post(f"/api/presence/orders/{o['id']}/reject", headers=h, json={"reason": ""})).status_code == 422
    assert (await http.post(f"/api/presence/orders/{o['id']}/reject", headers=h, json={"reason": "Not at the table"})).json() == {"already_handled": False}
    assert (await http.post(f"/api/presence/orders/{o['id']}/confirm", headers=h)).status_code == 409
    mine = (await phone.orders())["orders"][0]
    assert mine["state"] == "REJECTED" and mine["reject_reason"] == "Not at the table"
    assert (await db.orders.find_one({"_id": o["id"]}))["presence"] == "STAFF_REJECTED"
    assert await db.tickets.count_documents({"order_id": o["id"]}) == 0
    assert await db.audit_logs.count_documents({"event": "order_presence_rejected", "meta.order_id": o["id"]}) == 1


async def test_prs_06_client_claimed_verification_is_ignored(http):
    params, _ = await fresh_table(http)
    r = await Phone(http, params).order(await naan(), location=None, verified=True, presence="GEO_VERIFIED", state="RELEASED", role="HOST")
    assert r.json()["state"] == "AWAITING_CONFIRMATION"


async def test_prs_07_second_device_must_verify_separately(http):
    params, _, host, items = await table_with_host(http)
    assert (await host.order(items, location=None)).json()["state"] == "RELEASED"  # host's device is trusted
    guest = Phone(http, params, "Guest")
    gid = (await guest.join()).json()["me"]["id"]
    await host.act(gid, "approve")
    assert (await guest.order(items, location=None)).json()["state"] == "AWAITING_CONFIRMATION"
    assert (await guest.order(items, location=loc(north_m=10))).json()["state"] == "RELEASED"
    assert (await guest.order(items, location=None)).json()["state"] == "RELEASED"  # now trusted too


async def test_prs_08_no_coordinates_are_stored(http):
    params, table = await fresh_table(http)
    phone = Phone(http, params)
    spot = loc(north_m=33.3, acc=12.34)
    await phone.order(await naan(), location=spot)
    await Phone(http, params, "Other").join()
    s = await db.table_sessions.find_one({"table_id": table["_id"]})
    docs = [s, *await db.orders.find({"session_id": s["_id"]}).to_list(10), *await db.session_members.find({"session_id": s["_id"]}).to_list(10),
            *await db.idempotency_keys.find({"tenant_id": table["tenant_id"]}).sort("created_at", -1).limit(3).to_list(3),
            *await db.audit_logs.find({}).sort("created_at", -1).limit(20).to_list(20)]
    text = str(docs)
    for needle in ("latitude", "longitude", "accuracy", f"{spot['latitude']:.5f}", "12.34"):
        assert needle not in text, needle


async def test_prs_09_mode_off_is_unchanged_and_staff_always_always_awaits(http):
    owner = await staff(http, "owner", "pasta-lane")
    [lasagne] = await item_ids("pasta-lane", "Lasagne")
    try:
        await http.put("/api/ordering-settings", headers=owner, json={"presence_mode": "OFF"})
        params, _ = await fresh_table(http, "pasta-lane")
        o = (await Phone(http, params).order([{"item_id": lasagne["_id"], "qty": 1}], location=None)).json()
        assert o["state"] == "RELEASED" and len(o["tickets"]) == 1
        assert (await db.orders.find_one({"_id": o["id"]}))["presence"] is None
        await http.put("/api/ordering-settings", headers=owner, json={"presence_mode": "STAFF_ALWAYS"})
        params, _ = await fresh_table(http, "pasta-lane")
        o = (await Phone(http, params).order([{"item_id": lasagne["_id"], "qty": 1}], location=loc("pasta-lane"))).json()
        assert o["state"] == "AWAITING_CONFIRMATION"
    finally:
        await http.put("/api/ordering-settings", headers=owner, json={"presence_mode": "GEOFENCE_THEN_STAFF"})


async def test_prs_10_presence_settings_validation(http):
    owner, billing = await staff(http, "owner"), await staff(http)
    for bad in ({"presence_radius_m": 29}, {"presence_radius_m": 501}, {"presence_mode": "MAYBE"}, {"latitude": 12.0},
                {"latitude": 91, "longitude": 0}):
        assert (await http.put("/api/ordering-settings", headers=owner, json=bad)).status_code == 422, bad
    assert (await http.put("/api/ordering-settings", headers=billing, json={"presence_radius_m": 200})).status_code == 403
    r = (await http.put("/api/ordering-settings", headers=owner, json={"presence_radius_m": 100})).json()
    assert r["presence_mode"] == "GEOFENCE_THEN_STAFF" and r["latitude"] == HERE["spice-route"][0]


async def test_prs_11_tenant_isolation_on_confirm_reject_and_queue(http):
    b_params, _ = await fresh_table(http, "pasta-lane")
    [lasagne] = await item_ids("pasta-lane", "Lasagne")
    b_order = (await Phone(http, b_params).order([{"item_id": lasagne["_id"], "qty": 1}], location=None)).json()
    a = await staff(http, "owner")
    assert (await http.post(f"/api/presence/orders/{b_order['id']}/confirm", headers=a)).status_code == 404
    assert (await http.post(f"/api/presence/orders/{b_order['id']}/reject", headers=a, json={"reason": "x"})).status_code == 404
    assert b_order["id"] not in str((await http.get("/api/presence/queue", headers=a)).json())
    assert (await db.orders.find_one({"_id": b_order["id"]}))["state"] == "AWAITING_CONFIRMATION"
    assert (await http.post(f"/api/presence/orders/{b_order['id']}/confirm", headers=await staff(http, "counter1"))).status_code == 403


# ---------------- Part 3: group tables (TC-GRP) ----------------
async def test_grp_01_02_guest_needs_approval_then_orders_attributed(http):
    params, _, host, items = await table_with_host(http)
    guest = Phone(http, params, "Priya")
    r = await guest.order(items)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "join_required"
    st = await guest.state()
    assert st["blocked"] == "join_required" and st["host_name"] == "Host" and not st["can_order"]
    me = (await guest.join()).json()["me"]
    assert me["status"] == "PENDING" and me["role"] == "GUEST"
    assert (await guest.order(items)).status_code == 403
    assert (await guest.orders())["orders"] == []  # not approved: sees nothing of the table
    hs = await host.state()
    assert [p["name"] for p in hs["host"]["pending"]] == ["Priya"]
    assert (await host.act(me["id"], "approve")).json() == {"already_handled": False}
    assert (await host.act(me["id"], "approve")).json() == {"already_handled": True}  # once per guest
    o = (await guest.order(items)).json()
    assert o["member_name"] == "Priya" and o["state"] == "RELEASED"
    assert (await guest.order(items)).status_code == 201  # orders freely afterwards


async def test_grp_03_decline_blocks_re_request_but_staff_can_approve(http):
    params, _, host, items = await table_with_host(http)
    guest = Phone(http, params, "Nope")
    gid = (await guest.join()).json()["me"]["id"]
    await host.act(gid, "decline")
    r = await guest.join()
    assert r.status_code == 403 and r.json()["detail"]["code"] == "declined"
    assert (await guest.state())["blocked"] == "declined"
    assert (await Phone(http, params, "Nope").join()).status_code == 200  # (a new device is a new request)
    assert (await http.post(f"/api/presence/members/{gid}/approve", headers=await staff(http))).json() == {"already_handled": False}
    assert (await guest.order(items)).status_code == 201


async def test_grp_04_timeout_and_absent_host_escalate_to_staff_queue(http):
    params, _, host, _ = await table_with_host(http)
    await host.state()  # host page open
    gid = (await Phone(http, params, "Late").join()).json()["me"]["id"]
    h = await staff(http)
    queue = lambda: http.get("/api/presence/queue", headers=h)  # noqa: E731
    assert gid not in {j["id"] for j in (await queue()).json()["join_requests"]}
    await db.session_members.update_one({"_id": gid}, {"$set": {"requested_at": utcnow() - timedelta(seconds=91)}})
    j = next(j for j in (await queue()).json()["join_requests"] if j["id"] == gid)
    assert j["reason"] == "timeout" and j["host_name"] == "Host"
    gid2 = (await Phone(http, params, "Away").join()).json()["me"]["id"]
    hid = (await host.state())["me"]["id"]
    await db.session_members.update_one({"_id": hid}, {"$set": {"last_seen_at": utcnow() - timedelta(seconds=31)}})
    assert next(j for j in (await queue()).json()["join_requests"] if j["id"] == gid2)["reason"] == "host_away"


async def test_grp_05_host_and_staff_approving_at_once_is_handled_once(http):
    params, _, host, _ = await table_with_host(http)
    gid = (await Phone(http, params, "Both").join()).json()["me"]["id"]
    h = await staff(http)
    rs = await asyncio.gather(host.act(gid, "approve"), http.post(f"/api/presence/members/{gid}/approve", headers=h),
                              host.act(gid, "decline"), http.post(f"/api/presence/members/{gid}/decline", headers=h))
    assert sorted(r.json()["already_handled"] for r in rs) == [False, True, True, True]


async def test_grp_06_join_code_works_expires_and_locks_after_five_failures(http):
    params, table, host, items = await table_with_host(http)
    r = await http.post("/api/public/join-code", params=params, headers=host.h)
    code = r.json()["code"]
    assert len(code) == 4 and code.isdigit()
    wrong = f"{(int(code) + 1) % 10000:04d}"
    good = Phone(http, params, "Fast")
    await good.join()
    assert (await good.code(code)).json()["status"] == "APPROVED"
    assert (await good.order(items)).status_code == 201
    bad = Phone(http, params, "Guesser")
    await bad.join()
    codes = [(await bad.code(wrong)).status_code for _ in range(5)]
    assert codes == [403, 403, 403, 403, 423]
    assert (await bad.code(code)).status_code == 423  # locked for the session, even with the right code
    assert (await bad.state())["me"]["code_locked"] is True
    late = Phone(http, params, "Late")
    await late.join()
    await db.table_sessions.update_one({"table_id": table["_id"], "status": "open"}, {"$set": {"join_code_expires_at": utcnow() - timedelta(seconds=1)}})
    assert (await late.code(code)).status_code == 403  # expired
    guest = Phone(http, params, "NoHost")
    await guest.join()
    assert (await http.post("/api/public/join-code", params=params, headers=guest.h)).status_code == 403


async def test_grp_07_attribution_per_person_and_one_session(http):
    params, table, host, items = await table_with_host(http)
    guest = Phone(http, params, "Kiran")
    gid = (await guest.join()).json()["me"]["id"]
    await host.act(gid, "approve")
    await guest.order(items + items)
    await host.order(items)
    view = await host.orders()
    people = {p["name"]: p["total_paise"] for p in view["per_person"]}
    unit = view["orders"][0]["total_paise"]
    assert people == {"Host": 2 * unit, "Kiran": 2 * unit} and view["session_total_paise"] == 4 * unit
    assert [o["member_name"] for o in view["orders"]] == ["Host", "Kiran", "Host"]
    assert len({o["session_id"] async for o in db.orders.find({"table_id": table["_id"]})}) == 1
    live = next(s for s in (await http.get("/api/orders/live", headers=await staff(http))).json() if s["table_number"] == table["number"])
    assert {p["name"] for p in live["per_person"]} == {"Host", "Kiran"} and len(live["members"]) == 2


async def test_grp_08_removed_guest_cannot_order_but_orders_stay(http):
    params, _, host, items = await table_with_host(http)
    guest = Phone(http, params, "Gone")
    gid = (await guest.join()).json()["me"]["id"]
    await host.act(gid, "approve")
    o = (await guest.order(items)).json()
    assert (await host.act(gid, "remove")).status_code == 200
    r = await guest.order(items)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "removed"
    assert any(x["id"] == o["id"] and x["member_name"] == "Gone" for x in (await host.orders())["orders"])


async def test_grp_09_server_ignores_client_claimed_role(http):
    params, _, host, items = await table_with_host(http)
    guest = Phone(http, params, "Sneaky")
    me = (await guest.join(role="HOST", status="APPROVED")).json()["me"]
    assert (me["role"], me["status"]) == ("GUEST", "PENDING")
    assert (await guest.order(items, role="HOST")).status_code == 403
    hid = (await host.state())["me"]["id"]
    assert (await guest.act(hid, "remove")).status_code == 403
    assert (await guest.act(me["id"], "approve")).status_code == 403  # can't approve itself
    assert (await http.post("/api/public/join-code", params=params, headers=guest.h)).status_code == 403
    forged = Phone(http, params)
    forged.token = guest.token[:-3] + ("AAA" if not guest.token.endswith("AAA") else "BBB")
    assert (await forged.state())["me"] is None


async def test_grp_10_caps_on_pending_and_members(http):
    params, _, host, _ = await table_with_host(http)
    guests = [Phone(http, params, f"G{i}") for i in range(6)]
    codes = [(await g.join()).status_code for g in guests]
    assert codes == [200] * 5 + [429]
    for g in guests[:5]:
        await host.act((await g.state())["me"]["id"], "approve")
    extra = [Phone(http, params, f"X{i}") for i in range(3)]
    codes = [(await g.join()).status_code for g in extra]
    assert codes == [200, 200, 409]  # host + 5 + 2 = 8 members


async def test_grp_11_staff_reassigns_host_and_seed_has_pending_guest(http):
    params, table, host, items = await table_with_host(http)
    guest = Phone(http, params, "NewHost")
    gid = (await guest.join()).json()["me"]["id"]
    h = await staff(http)
    s = await db.table_sessions.find_one({"table_id": table["_id"], "status": "open"})
    assert (await http.post(f"/api/presence/sessions/{s['_id']}/host", headers=h, json={"member_id": gid})).status_code == 422  # pending
    await http.post(f"/api/presence/members/{gid}/approve", headers=h)
    assert (await http.post(f"/api/presence/sessions/{s['_id']}/host", headers=h, json={"member_id": gid})).json()["role"] == "HOST"
    assert (await guest.state())["host"] is not None and (await host.state())["host"] is None
    tid = (await tenant("spice-route"))["_id"]
    seed_s = await db.table_sessions.find_one({"tenant_id": tid, "table_number": 3, "status": "open"})
    seeded = await db.session_members.find({"session_id": seed_s["_id"]}).to_list(5)
    assert {(m["name"], m["role"], m["status"]) for m in seeded} == {("Meera", "HOST", "APPROVED"), ("Ravi", "GUEST", "PENDING")}
    assert "Ravi" in {j["name"] for j in (await http.get("/api/presence/queue", headers=h)).json()["join_requests"]}


async def test_grp_12_tenant_isolation_on_join_approve_decline(http):
    b_params, b_table, b_host, b_items = await table_with_host(http, "pasta-lane")
    b_guest = Phone(http, b_params, "BGuest")
    b_gid = (await b_guest.join()).json()["me"]["id"]
    a_params, _, a_host, _ = await table_with_host(http)
    # Tenant A staff and A's host cannot act on B's join request
    a = await staff(http, "owner")
    for action in ("approve", "decline"):
        assert (await http.post(f"/api/presence/members/{b_gid}/{action}", headers=a)).status_code == 404
        assert (await a_host.act(b_gid, action)).status_code == 404
    b_s = await db.table_sessions.find_one({"table_id": b_table["_id"], "status": "open"})
    assert (await http.post(f"/api/presence/sessions/{b_s['_id']}/host", headers=a, json={"member_id": b_gid})).status_code == 404
    assert b_gid not in str((await http.get("/api/presence/queue", headers=a)).json())
    # B's device token means nothing at A's table, and B's member can't join A's table with it as an approved member
    cross = Phone(http, a_params)
    cross.token = b_host.token
    assert (await cross.state())["me"] is None
    assert (await cross.order(b_items)).status_code in (403, 422)
    assert (await db.session_members.find_one({"_id": b_gid}))["status"] == "PENDING"
