"""Milestone 5: bills (BIL-*), payments (PAY-*), cancellations, PDF and share links."""
import asyncio
from datetime import timedelta

from app_core.billing import sign_link
from app_core.db import db
from tests.conftest import bearer, login_as
from tests.test_m3_m4_orders import item_ids, tenant
from tests.test_presence_groups import Phone, fresh_table, staff


async def session_of(table):
    return await db.table_sessions.find_one({"table_id": table["_id"], "status": {"$ne": "closed"}})


async def sample_table(http):
    """Host: 2 x Paneer Tikka (Rs 280, 5%). Guest: 1 x Fresh Lime Soda (Rs 110, 18%)."""
    params, table = await fresh_table(http)
    paneer, soda = await item_ids("spice-route", "Paneer Tikka", "Fresh Lime Soda")
    host, guest = Phone(http, params, "Asha"), Phone(http, params, "Ravi")
    assert (await host.order([{"item_id": paneer["_id"], "qty": 2}])).status_code == 201
    gid = (await guest.join()).json()["me"]["id"]
    await host.act(gid, "approve")
    assert (await guest.order([{"item_id": soda["_id"], "qty": 1}])).status_code == 201
    return params, table, host, guest


async def complete(http, h, table):
    s = await session_of(table)
    return await http.post("/api/bills", headers=h, json={"session_id": s["_id"]})


async def test_bill_maths_matches_hand_calculation_and_per_person_adds_up(http):
    h = await staff(http)
    assert (await http.get("/api/ordering-settings", headers=h)).json()["service_charge_bps"] == 500  # seeded 5%
    _, table, _, _ = await sample_table(http)
    r = await complete(http, h, table)
    assert r.status_code == 201, r.text
    b = r.json()
    # Paneer: 2 x 280.00 = 560.00, GST 5% = 28.00.  Soda: 110.00, GST 18% = 19.80.
    # Items 670.00 + GST 47.80 + service 5% of 670.00 = 33.50 -> 751.30 -> rounds to 751.00 (round-off -0.30).
    assert [(ln["name"], ln["subtotal_paise"], ln["tax_paise"]) for ln in b["lines"]] == [("Paneer Tikka", 56000, 2800), ("Fresh Lime Soda", 11000, 1980)]
    assert b["tax_breakdown"] == [{"rate": 5, "taxable_paise": 56000, "tax_paise": 2800}, {"rate": 18, "taxable_paise": 11000, "tax_paise": 1980}]
    assert (b["items_subtotal_paise"], b["tax_paise"], b["service_charge_paise"], b["round_off_paise"], b["total_paise"]) == (67000, 4780, 3350, -30, 75100)
    assert (b["paid_paise"], b["balance_paise"]) == (0, 75100)
    people = {p["name"]: p for p in b["per_person"]}
    # Asha: 588.00 + service 28.00 - 0.25 = 615.75; Ravi: 129.80 + 5.50 - 0.05 = 135.25
    assert (people["Asha"]["total_paise"], people["Ravi"]["total_paise"]) == (61575, 13525)
    assert sum(p["total_paise"] for p in b["per_person"]) == b["total_paise"]
    assert sum(p["service_charge_paise"] for p in b["per_person"]) == 3350 and sum(p["round_off_paise"] for p in b["per_person"]) == -30
    s = await db.table_sessions.find_one({"_id": b["session_id"]})
    assert s["status"] == "closed" and s["bill_id"] == b["id"]


async def test_double_complete_and_parallel_completes_create_one_bill(http):
    h, h2 = await staff(http), await staff(http, "owner")
    _, table, _, _ = await sample_table(http)
    first = await complete(http, h, table)
    again = await http.post("/api/bills", headers=h2, json={"session_id": first.json()["session_id"]})
    assert (first.status_code, again.status_code) == (201, 200) and first.json()["id"] == again.json()["id"] and again.json()["already_completed"]

    _, table2, _, _ = await sample_table(http)
    tid = (await tenant("spice-route"))["_id"]
    before = (await db.sequences.find_one({"_id": f"{tid}:bill"}))["seq"]
    sid = (await session_of(table2))["_id"]
    rs = await asyncio.gather(*[http.post("/api/bills", headers=h if i % 2 else h2, json={"session_id": sid}) for i in range(6)])
    assert sorted(r.status_code for r in rs) == [200] * 5 + [201] and len({r.json()["id"] for r in rs}) == 1
    assert await db.bills.count_documents({"session_id": sid}) == 1
    assert (await db.sequences.find_one({"_id": f"{tid}:bill"}))["seq"] == before + 1 == rs[0].json()["number"]


async def test_bills_are_immutable_void_and_reissue_with_audit_and_payments_carry(http):
    h = await staff(http)
    _, table, host, _ = await sample_table(http)
    b = (await complete(http, h, table)).json()
    for method in ("put", "patch", "delete"):
        assert (await getattr(http, method)(f"/api/bills/{b['id']}", headers=h)).status_code == 405
    assert (await http.post(f"/api/bills/{b['id']}/payments", headers=h, json={"method": "CASH", "amount_paise": 20000})).json()["balance_paise"] == 55100
    o = (await host.orders())  # session closed: host token no longer sees it; use DB for the order id
    assert o["orders"] == []
    order = await db.orders.find_one({"session_id": b["session_id"], "member_name": "Ravi"})
    assert (await http.post(f"/api/orders/{order['_id']}/cancel", headers=h, json={"reason": "late"})).status_code == 409  # bill issued
    assert (await http.post(f"/api/bills/{b['id']}/void", headers=h, json={"reason": ""})).status_code == 422
    v = (await http.post(f"/api/bills/{b['id']}/void", headers=h, json={"reason": "Soda not served"})).json()
    assert v["status"] == "VOID" and v["void_reason"] == "Soda not served"
    assert (await http.post(f"/api/bills/{b['id']}/void", headers=h, json={"reason": "x"})).status_code == 409
    assert (await http.post(f"/api/bills/{b['id']}/payments", headers=h, json={"method": "UPI", "amount_paise": 100})).status_code == 409
    assert (await http.post(f"/api/orders/{order['_id']}/lines/0/cancel", headers=h, json={"reason": "Not served"})).status_code == 200
    assert (await db.orders.find_one({"_id": order["_id"]}))["state"] == "CANCELLED"  # its only line
    nb = (await complete(http, h, table)).json()
    assert nb["number"] != b["number"] and nb["replaces_bill_id"] == b["id"]
    # 560.00 + 28.00 + 28.00 service = 616.00; payment of 200.00 carried over
    assert (nb["total_paise"], nb["paid_paise"], nb["balance_paise"]) == (61600, 20000, 41600)
    stored = (await db.bills.find_one({"_id": b["id"]}))["lines"]  # the void bill is unchanged
    assert [{k: v for k, v in ln.items() if k != "member_id"} for ln in stored] == b["lines"]
    events = {e["event"] async for e in db.audit_logs.find({"meta.bill_id": {"$in": [b["id"], nb["id"]]}})}
    assert {"bill_issued", "payment_recorded", "bill_voided", "bill_reissued"} <= events
    assert await db.audit_logs.count_documents({"event": "order_item_cancelled", "meta.order_id": order["_id"]}) == 1


async def test_cancel_order_and_item_before_billing_and_awaiting_blocks_complete(http):
    h = await staff(http)
    params, table, host, guest = await sample_table(http)
    [naan] = await item_ids("spice-route", "Butter Naan")
    extra = (await host.order([{"item_id": naan["_id"], "qty": 3}, {"item_id": naan["_id"], "qty": 1, "note": "crispy"}])).json()
    assert (await http.post(f"/api/orders/{extra['id']}/lines/5/cancel", headers=h, json={"reason": "x"})).status_code == 404
    assert (await http.post(f"/api/orders/{extra['id']}/lines/0/cancel", headers=h, json={"reason": "Ordered twice"})).status_code == 200
    assert (await http.post(f"/api/orders/{extra['id']}/lines/0/cancel", headers=h, json={"reason": "again"})).status_code == 409
    t = await db.tickets.find_one({"order_id": extra["id"]})
    assert t["lines"][0]["cancelled"] is True and not t["lines"][1].get("cancelled")
    late = Phone(http, params, "Late")
    gid = (await late.join()).json()["me"]["id"]
    await host.act(gid, "approve")
    waiting = (await late.order([{"item_id": naan["_id"], "qty": 1}], location=None)).json()
    assert (await complete(http, h, table)).status_code == 409  # awaiting confirmation
    assert (await http.post(f"/api/orders/{waiting['id']}/cancel", headers=h, json={"reason": "Left"})).status_code == 200
    assert await db.audit_logs.count_documents({"event": "order_cancelled", "meta.order_id": waiting["id"]}) == 1
    b = (await complete(http, h, table)).json()
    assert [ln["qty"] for ln in b["lines"] if ln["name"] == "Butter Naan"] == [1]


async def test_payments_paid_and_balance(http):
    h = await staff(http)
    _, table, _, _ = await sample_table(http)
    b = (await complete(http, h, table)).json()
    pay = lambda m, a: http.post(f"/api/bills/{b['id']}/payments", headers=h, json={"method": m, "amount_paise": a})  # noqa: E731
    assert (await pay("CHEQUE", 100)).status_code == 422 and (await pay("CASH", 0)).status_code == 422
    assert (await pay("CASH", 75101)).status_code == 422  # more than the balance
    assert (await pay("UPI", 50000)).json()["balance_paise"] == 25100
    rs = await asyncio.gather(pay("CARD", 25100), pay("CASH", 25100))  # two cashiers at once: only one fits
    assert sorted(r.status_code for r in rs) == [200, 422]
    final = (await http.get(f"/api/bills/{b['id']}", headers=h)).json()
    assert (final["paid_paise"], final["balance_paise"], [p["method"] for p in final["payments"]][:1]) == (75100, 0, ["UPI"])
    assert (await http.post(f"/api/bills/{b['id']}/payments", headers=await staff(http, "counter1"), json={"method": "CASH", "amount_paise": 1})).status_code == 403


async def test_pdf_is_branded(http):
    h = await staff(http)
    _, table, _, _ = await sample_table(http)
    b = (await complete(http, h, table)).json()
    r = await http.get(f"/api/bills/{b['id']}/pdf", headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF")
    pdf = r.content
    for text in (f"Bill #{b['number']}", "Spice Route", f"Table {table['number']}", "Asha", "Ravi", "751.00", "Round off", "IST"):
        assert text.encode() in pdf, text
    from reportlab.lib.colors import HexColor
    col = HexColor((await tenant("spice-route"))["primary_color"])
    fills = [tuple(round(float(x), 3) for x in m.split()[:3]) for m in __import__("re").findall(rb"([\d.]+ [\d.]+ [\d.]+) rg", pdf)]
    assert (round(col.red, 3), round(col.green, 3), round(col.blue, 3)) in fills  # the brand colour is used
    assert b"/Subtype /Image" in pdf  # the logo


async def test_share_links_whatsapp_sms_expiry_and_reissue(http):
    h = await staff(http)
    _, table, _, _ = await sample_table(http)
    b = (await complete(http, h, table)).json()
    s = (await http.post(f"/api/bills/{b['id']}/share", headers=h, json={"phone": "98765 43210"})).json()
    assert s["whatsapp_url"].startswith("https://wa.me/919876543210?text=") and s["sms_url"].startswith("sms:+919876543210?&body=")
    assert "751.00" in s["text"] and s["url"] in s["text"]
    path = s["url"].split("/api", 1)[1]
    r = await http.get(f"/api{path}")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    tid = (await tenant("spice-route"))["_id"]
    old, _ = sign_link(tid, b["id"], timedelta(seconds=-5))
    r = await http.get(f"/api/public/bills/{old}")
    assert r.status_code == 410 and r.json()["detail"]["code"] == "expired"
    assert (await http.get(f"/api/public/bills/{old[:-2]}xx")).status_code == 404
    again = (await http.post(f"/api/bills/{b['id']}/share", headers=h, json={})).json()  # re-issue the link
    assert again["url"] != s["url"] and (await http.get("/api" + again["url"].split("/api", 1)[1])).status_code == 200
    await http.post(f"/api/bills/{b['id']}/void", headers=h, json={"reason": "fix"})
    assert (await http.get(f"/api{path}")).json()["detail"]["code"] == "replaced"
    assert (await http.post(f"/api/bills/{b['id']}/share", headers=h, json={})).status_code == 409


async def test_billing_lists_open_and_overdue_with_running_totals_and_seeded_bills(http):
    h = await staff(http)
    sessions = (await http.get("/api/orders/live", headers=h)).json()
    assert any(s["expired"] for s in sessions) and all(s["total_paise"] >= 0 for s in sessions)
    bills = (await http.get("/api/bills", headers=h)).json()
    seeded = [b for b in bills if b["table_number"] == 2 and b["balance_paise"] == 0 and b["payments"]]
    assert seeded and seeded[0]["service_charge_bps"] == 500
    b_bills = (await http.get("/api/bills", headers=bearer(await login_as(http, "billing", "pasta-lane")))).json()
    assert any(len(b["payments"]) == 2 and b["balance_paise"] == 0 for b in b_bills)


async def test_tenant_isolation_on_billing_endpoints(http):
    b_h = bearer(await login_as(http, "billing", "pasta-lane"))
    b_bill = (await http.get("/api/bills", headers=b_h)).json()[0]
    a = await staff(http, "owner")
    for method, path, body in (("get", f"/api/bills/{b_bill['id']}", None), ("get", f"/api/bills/{b_bill['id']}/pdf", None),
                               ("post", f"/api/bills/{b_bill['id']}/void", {"reason": "x"}),
                               ("post", f"/api/bills/{b_bill['id']}/payments", {"method": "CASH", "amount_paise": 1}),
                               ("post", f"/api/bills/{b_bill['id']}/share", {}),
                               ("post", "/api/bills", {"session_id": b_bill["session_id"]})):
        kw = {"json": body} if body is not None else {}
        assert (await getattr(http, method)(path, headers=a, **kw)).status_code == 404, path
    assert b_bill["id"] not in str((await http.get("/api/bills", headers=a)).json())
    b_tid = (await tenant("pasta-lane"))["_id"]
    b_order = await db.orders.find_one({"tenant_id": b_tid})
    assert (await http.post(f"/api/orders/{b_order['_id']}/cancel", headers=a, json={"reason": "x"})).status_code == 404
    assert (await http.post(f"/api/orders/{b_order['_id']}/lines/0/cancel", headers=a, json={"reason": "x"})).status_code == 404
    # A forged link: Tenant A's id with Tenant B's bill id finds nothing
    forged, _ = sign_link((await tenant("spice-route"))["_id"], b_bill["id"], timedelta(minutes=5))
    assert (await http.get(f"/api/public/bills/{forged}")).status_code == 404
    assert (await db.bills.find_one({"_id": b_bill["id"]}))["status"] == "ISSUED"
