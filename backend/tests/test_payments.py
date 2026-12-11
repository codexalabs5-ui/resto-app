"""Milestone 6: pay-first UPI through the PaymentProvider interface with the mock provider (TC-PAY-01..13),
and GST on the service charge (service_charge_taxable)."""
import re
from datetime import timedelta

from app_core.db import db
from app_core.models import utcnow
from app_core.payment_provider import FAILED_EVENT, SUCCEEDED, get_provider
from tests.conftest import bearer, login_as
from tests.test_billing import complete, sample_table
from tests.test_m3_m4_orders import item_ids, tenant
from tests.test_presence_groups import Phone, fresh_table, staff

WEBHOOK = "/api/payments/webhook/mock_upi"


async def deliver(http, ref, kind=SUCCEEDED, amount=None, raw_sig=None):
    pay = await db.online_payments.find_one({"provider_ref": ref})
    raw, sig = raw_sig or get_provider().event(ref, kind, pay["amount_paise"] if amount is None else amount)
    return await http.post(WEBHOOK, content=raw, headers={"X-Mock-Upi-Signature": sig, "Content-Type": "application/json"})


async def pay_first_order(http, slug="spice-route", location="here", phone=None):
    params, table = await fresh_table(http, slug)
    [it] = await item_ids(slug, "Lasagne" if slug == "pasta-lane" else "Butter Naan")
    phone = phone or Phone(http, params, "Payer")
    r = await phone.order([{"item_id": it["_id"], "qty": 2}], location=location, pay_first=True)
    return r, phone, params, table


async def state(order_id):
    o = await db.orders.find_one({"_id": order_id})
    return o["state"], await db.tickets.count_documents({"order_id": order_id})


async def set_settings(http, slug="spice-route", **kw):
    r = await http.put("/api/ordering-settings", headers=bearer(await login_as(http, "owner", slug)), json=kw)
    assert r.status_code == 200, r.text


async def expire_now(order):
    past = utcnow() - timedelta(seconds=1)
    await db.online_payments.update_one({"_id": order["payment"]["id"]}, {"$set": {"expires_at": past}})
    await db.orders.update_one({"_id": order["id"]}, {"$set": {"payment_expires_at": past}})


def ref_of(order):
    return order["payment"]["redirect_url"].rsplit("/", 1)[1]


async def test_pay01_pay_first_order_not_visible_to_counters_until_paid(http):
    r, _, _, _ = await pay_first_order(http)
    assert r.status_code == 201, r.text
    o = r.json()
    assert o["state"] == "PENDING_PAYMENT" and o["payment"]["status"] == "CREATED" and o["payment"]["amount_paise"] == o["total_paise"]
    assert await state(o["id"]) == ("PENDING_PAYMENT", 0)
    counter = bearer(await login_as(http, "counter1", "spice-route"))
    assert o["number"] not in [t["order_number"] for t in (await http.get("/api/tickets", headers=counter)).json()]
    assert (await deliver(http, ref_of(o))).json()["result"] == "paid"
    assert await state(o["id"]) == ("RELEASED", 1)
    assert o["number"] in [t["order_number"] for t in (await http.get("/api/tickets", headers=counter)).json()]


async def test_pay02_failed_and_abandoned_payments_never_reach_counters(http):
    r, _, _, _ = await pay_first_order(http)
    failed = r.json()
    page = await http.get(f"/api/dev/mock-upi/{ref_of(failed)}")
    assert page.status_code == 200 and "Mock UPI" in page.text and "Payment fails" in page.text
    res = await http.post(f"/api/dev/mock-upi/{ref_of(failed)}/fail")  # the dev mock page
    assert res.status_code == 303 and res.headers["location"].startswith("/r/spice-route/orders?t=")
    assert await state(failed["id"]) == ("PENDING_PAYMENT", 0)  # M7: kept for a retry until it expires
    assert (await db.orders.find_one({"_id": failed["id"]}))["payment_status"] == "FAILED"
    r, _, _, _ = await pay_first_order(http)
    abandoned = r.json()
    assert (await http.post(f"/api/dev/mock-upi/{ref_of(abandoned)}/abandon")).status_code == 303
    assert await state(abandoned["id"]) == ("PENDING_PAYMENT", 0)
    await expire_now(abandoned)
    await http.get("/api/presence/queue", headers=await staff(http))  # any read sweeps expired payments
    assert await state(abandoned["id"]) == ("CANCELLED", 0)
    assert (await db.online_payments.find_one({"_id": abandoned["payment"]["id"]}))["status"] == "EXPIRED"


async def test_pay03_invalid_signature_rejected(http):
    r, _, _, _ = await pay_first_order(http)
    o = r.json()
    raw, sig = get_provider().event(ref_of(o), SUCCEEDED, o["total_paise"])
    assert (await deliver(http, ref_of(o), raw_sig=(raw, "0" * 64))).status_code == 401
    assert (await deliver(http, ref_of(o), raw_sig=(raw.replace(b"succeeded", b"failed"), sig))).status_code == 401  # tampered
    assert (await http.post(WEBHOOK, content=raw)).status_code == 401  # no signature
    assert await state(o["id"]) == ("PENDING_PAYMENT", 0)


async def test_pay04_duplicate_webhook_processed_once(http):
    r, _, _, _ = await pay_first_order(http)
    o = r.json()
    hook = get_provider().event(ref_of(o), SUCCEEDED, o["total_paise"])
    results = [(await deliver(http, ref_of(o), raw_sig=hook)).json()["result"] for _ in range(3)]
    assert results == ["paid", "duplicate", "duplicate"] and await state(o["id"]) == ("RELEASED", 1)
    r, _, _, _ = await pay_first_order(http)
    o2 = r.json()
    assert (await http.post(f"/api/dev/mock-upi/{ref_of(o2)}/duplicate")).status_code == 303  # mock delivers it twice
    assert await state(o2["id"]) == ("RELEASED", 1)
    assert await db.payment_events.count_documents({"provider_ref": ref_of(o2)}) == 1


async def test_pay05_webhook_before_customer_returns(http):
    r, phone, params, _ = await pay_first_order(http)
    o = r.json()
    await deliver(http, ref_of(o))  # the customer is still on the UPI app
    back = await http.get(f"/api/public/payments/{o['payment']['id']}", params=params, headers=phone.h)
    assert back.status_code == 200 and back.json()["status"] == "PAID" and back.json()["order_state"] == "RELEASED"
    assert (await http.get(f"/api/public/payments/{o['payment']['id']}", params=params)).status_code == 404  # other device


async def test_pay06_paid_but_browser_closed(http):
    r, _, _, table = await pay_first_order(http)
    o = r.json()
    await deliver(http, ref_of(o))  # no customer request ever follows
    sessions = (await http.get("/api/orders/live", headers=await staff(http))).json()
    [s] = [s for s in sessions if s["table_number"] == table["number"]]
    assert [x["state"] for x in s["orders"]] == ["RELEASED"] and s["total_paise"] == o["total_paise"]


async def test_pay07_amount_mismatch_flagged_and_not_released(http):
    h = await staff(http)
    r, _, _, table = await pay_first_order(http)
    o = r.json()
    assert (await deliver(http, ref_of(o), amount=o["total_paise"] - 100)).json()["result"] == "flagged"
    assert await state(o["id"]) == ("PAYMENT_HOLD", 0)
    [f] = [f for f in (await http.get("/api/online-payments", headers=h)).json() if f["order_id"] == o["id"]]
    assert f["flag"] == "AMOUNT_MISMATCH" and f["received_paise"] == o["total_paise"] - 100
    assert (await complete(http, h, table)).status_code == 409  # flagged payment blocks the bill
    assert (await http.post(f"/api/online-payments/{f['id']}/release", headers=h)).status_code == 200  # manual decision
    assert await state(o["id"]) == ("RELEASED", 1)
    b = (await complete(http, h, table)).json()
    assert b["paid_paise"] == o["total_paise"] - 100  # only what was actually received is credited


async def test_pay08_payment_after_expiry_flagged_never_released(http):
    h = await staff(http)
    r, _, _, _ = await pay_first_order(http)
    o = r.json()
    await expire_now(o)
    assert (await deliver(http, ref_of(o))).json()["result"] == "flagged"
    assert await state(o["id"]) == ("CANCELLED", 0)
    [f] = [f for f in (await http.get("/api/online-payments", headers=h)).json() if f["order_id"] == o["id"]]
    assert f["flag"] == "PAID_AFTER_EXPIRY" and f["status"] == "PAID"
    assert (await deliver(http, ref_of(o))).json()["result"] == "ignored"  # a second (new) event changes nothing
    assert await state(o["id"]) == ("CANCELLED", 0)
    rf = await http.post(f"/api/online-payments/{f['id']}/refund", headers=h, json={"reason": "Order expired"})
    assert rf.status_code == 200 and rf.json()["refunded_paise"] == o["total_paise"] and rf.json()["resolved"]
    assert await db.audit_logs.count_documents({"event": "payment_refunded", "meta.payment_id": f["id"]}) == 1


async def test_pay09_payment_mode_enforced_for_each_mode(http):
    # BOTH (Spice Route): both options offered and accepted
    params, _ = await fresh_table(http)
    assert (await http.get("/api/public/menu", params=params)).json()["restaurant"]["payment_options"] == ["UPI_NOW", "PAY_LATER"]
    [naan] = await item_ids("spice-route", "Butter Naan")
    p = Phone(http, params, "Both")
    assert (await p.order([{"item_id": naan["_id"], "qty": 1}])).status_code == 201
    assert (await p.order([{"item_id": naan["_id"], "qty": 1}], pay_first=True)).status_code == 201
    # PAY_LATER_ONLY (Pasta Lane)
    r, _, params_b, _ = await pay_first_order(http, "pasta-lane")
    assert r.status_code == 409
    assert (await http.get("/api/public/menu", params=params_b)).json()["restaurant"]["payment_options"] == ["PAY_LATER"]
    # UPI_ONLY (Spice Route switched for this test)
    await set_settings(http, payment_mode="UPI_ONLY")
    try:
        params, _ = await fresh_table(http)
        assert (await http.get("/api/public/menu", params=params)).json()["restaurant"]["payment_options"] == ["UPI_NOW"]
        p = Phone(http, params, "Upi")
        assert (await p.order([{"item_id": naan["_id"], "qty": 1}])).status_code == 409
        assert (await p.order([{"item_id": naan["_id"], "qty": 1}], pay_first=True)).status_code == 201
    finally:
        await set_settings(http, payment_mode="BOTH")


async def test_pay10_presence_and_payment_both_required(http):
    h = await staff(http)
    # a) presence unconfirmed: staff confirmation alone never releases an unpaid order
    r, _, _, _ = await pay_first_order(http, location=None)
    o = r.json()
    queue = (await http.get("/api/presence/queue", headers=h)).json()["orders"]
    [q] = [x for x in queue if x["id"] == o["id"]]
    assert q["payment_status"] == "CREATED" and q["state"] == "PENDING_PAYMENT"
    assert (await http.post(f"/api/presence/orders/{o['id']}/confirm", headers=h)).status_code == 200
    assert (await http.post(f"/api/presence/orders/{o['id']}/confirm", headers=h)).json()["already_handled"]
    assert await state(o["id"]) == ("PENDING_PAYMENT", 0)
    await deliver(http, ref_of(o))
    assert await state(o["id"]) == ("RELEASED", 1)
    # b) paid first, presence still unconfirmed: waits in the queue (shown as paid) until staff confirm
    r, _, _, _ = await pay_first_order(http, location=None)
    o = r.json()
    await deliver(http, ref_of(o))
    assert await state(o["id"]) == ("AWAITING_CONFIRMATION", 0)
    [q] = [x for x in (await http.get("/api/presence/queue", headers=h)).json()["orders"] if x["id"] == o["id"]]
    assert q["payment_status"] == "PAID"
    await http.post(f"/api/presence/orders/{o['id']}/confirm", headers=h)
    assert await state(o["id"]) == ("RELEASED", 1)
    # c) an unpaid order can't be forced through by staff reject/confirm races either
    r, _, _, _ = await pay_first_order(http, location=None)
    assert (await http.post(f"/api/presence/orders/{r.json()['id']}/reject", headers=h, json={"reason": "x"})).status_code == 409


async def test_pay11_paid_amount_credited_on_final_bill_and_shares_add_up(http):
    h = await staff(http)
    params, table = await fresh_table(http)
    paneer, soda = await item_ids("spice-route", "Paneer Tikka", "Fresh Lime Soda")
    host, guest = Phone(http, params, "Asha"), Phone(http, params, "Ravi")
    o = (await host.order([{"item_id": paneer["_id"], "qty": 2}], pay_first=True)).json()
    await deliver(http, ref_of(o))
    gid = (await guest.join()).json()["me"]["id"]
    await host.act(gid, "approve")
    assert (await guest.order([{"item_id": soda["_id"], "qty": 1}])).status_code == 201  # pay later
    b = (await complete(http, h, table)).json()
    assert b["total_paise"] == 75100  # same hand-calculated bill as the pay-later sample
    [online] = [p for p in b["payments"] if p["method"] == "UPI_ONLINE"]
    assert online["amount_paise"] == o["total_paise"] == 58800  # items + GST paid up front; service + round-off at billing
    assert (b["paid_paise"], b["balance_paise"]) == (58800, 75100 - 58800)
    people = {p["name"]: p for p in b["per_person"]}
    assert people["Asha"]["prepaid_paise"] == 58800 and people["Ravi"]["prepaid_paise"] == 0
    assert sum(p["total_paise"] for p in b["per_person"]) == b["total_paise"]
    pdf = (await http.get(f"/api/bills/{b['id']}/pdf", headers=h)).content
    assert b"Paid online" in pdf and b"163.00" in pdf  # balance shown


async def test_pay12_refund_updates_paid_and_balance(http):
    h = await staff(http)
    params, table = await fresh_table(http)
    [paneer] = await item_ids("spice-route", "Paneer Tikka")
    o = (await Phone(http, params, "Asha").order([{"item_id": paneer["_id"], "qty": 1}], pay_first=True)).json()
    await deliver(http, ref_of(o))
    b = (await complete(http, h, table)).json()
    b = (await http.post(f"/api/bills/{b['id']}/payments", headers=h, json={"method": "CASH", "amount_paise": b["balance_paise"]})).json()
    assert b["balance_paise"] == 0
    url = f"/api/bills/{b['id']}/payments/0/refunds"
    assert (await http.post(url, headers=h, json={"amount_paise": 29401, "reason": "x"})).status_code == 422  # more than paid
    assert (await http.post(url, headers=h, json={"amount_paise": 100, "reason": ""})).status_code == 422  # reason required
    nb = (await http.post(url, headers=h, json={"amount_paise": 5000, "reason": "Cold food"})).json()
    assert (nb["paid_paise"], nb["balance_paise"]) == (b["paid_paise"] - 5000, 5000)
    assert nb["payments"][0]["refunded_paise"] == 5000 and nb["refunds"][0]["reason"] == "Cold food"
    assert (await db.online_payments.find_one({"_id": o["payment"]["id"]}))["refunded_paise"] == 5000
    assert await db.audit_logs.count_documents({"event": "payment_refunded", "meta.bill_id": b["id"]}) == 1
    assert (await http.post(f"/api/bills/{b['id']}/payments/9/refunds", headers=h, json={"amount_paise": 1, "reason": "x"})).status_code == 404
    pdf = (await http.get(f"/api/bills/{b['id']}/pdf", headers=h)).content
    assert b"Refund: Cold food" in pdf


async def test_pay13_tenant_isolation_on_payment_endpoints(http):
    r, phone, params, _ = await pay_first_order(http)  # Tenant A (Spice Route) payment
    o = r.json()
    await deliver(http, ref_of(o), amount=1)  # flagged (mismatch), so the billing actions apply
    a_pay = o["payment"]["id"]
    b_h = bearer(await login_as(http, "billing", "pasta-lane"))
    assert a_pay not in str((await http.get("/api/online-payments", headers=b_h)).json())
    for path, body in ((f"/api/online-payments/{a_pay}/refund", {"reason": "x"}), (f"/api/online-payments/{a_pay}/release", None)):
        assert (await http.post(path, headers=b_h, **({"json": body} if body else {}))).status_code == 404
    b_params, _ = await fresh_table(http, "pasta-lane")
    assert (await http.get(f"/api/public/payments/{a_pay}", params=b_params, headers=phone.h)).status_code == 404
    a_bill = (await http.get("/api/bills", headers=await staff(http))).json()[0]
    assert (await http.post(f"/api/bills/{a_bill['id']}/payments/0/refunds", headers=b_h, json={"amount_paise": 1, "reason": "x"})).status_code == 404
    assert (await db.online_payments.find_one({"_id": a_pay}))["resolved"] is False
    ev = await db.payment_events.find_one({"provider_ref": ref_of(o)})
    assert ev["tenant_id"] == (await tenant("spice-route"))["_id"]


async def test_failure_webhook_cancels_and_late_success_after_failure_is_flagged(http):
    r, _, _, _ = await pay_first_order(http)
    o = r.json()
    assert (await deliver(http, ref_of(o), kind=FAILED_EVENT, amount=o["total_paise"])).json()["result"] == "failed"
    assert (await deliver(http, ref_of(o))).json()["result"] == "flagged"
    assert await state(o["id"]) == ("PAYMENT_HOLD", 0)  # M7: the order waits (retry possible), so the late success holds it
    assert (await db.online_payments.find_one({"_id": o["payment"]["id"]}))["flag"] == "PAID_AFTER_FAILURE"


async def test_service_charge_taxable_at_highest_item_rate(http):
    h = await staff(http)
    await set_settings(http, service_charge_taxable=True)
    try:
        assert (await http.get("/api/ordering-settings", headers=h)).json()["service_charge_taxable"] is True
        _, table, _, _ = await sample_table(http)  # 5% and 18% items -> service charge taxed at 18%
        b = (await complete(http, h, table)).json()
        # service 33.50; GST 18% of 33.50 = 6.03; 670.00 + 47.80 + 33.50 + 6.03 = 757.33 -> 757.00
        assert (b["service_charge_paise"], b["service_charge_tax_rate"], b["service_charge_tax_paise"]) == (3350, 18, 603)
        assert (b["round_off_paise"], b["total_paise"]) == (-33, 75700)
        assert sum(p["total_paise"] for p in b["per_person"]) == 75700 and sum(p["service_charge_tax_paise"] for p in b["per_person"]) == 603
        pdf = (await http.get(f"/api/bills/{b['id']}/pdf", headers=h)).content
        assert b"GST 18% on service charge" in pdf and re.search(rb"6\.03", pdf)
    finally:
        await set_settings(http, service_charge_taxable=False)
    _, table, _, _ = await sample_table(http)
    b = (await complete(http, h, table)).json()
    assert (b["service_charge_tax_paise"], b["total_paise"]) == (0, 75100)  # default: not taxed
