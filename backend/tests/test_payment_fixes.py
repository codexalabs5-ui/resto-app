"""Step A2 payment fixes (PAY-05..08, TC-PAY-07/08/12 edge cases):
P1 a refund is recorded only after the gateway accepted it; P2 a lost compare-and-set re-reads the payment;
P3 crash recovery and the expiry race also cover flagged payments."""
import pytest

from app_core import payments
from app_core.db import db
from app_core.payment_provider import SUCCEEDED, MockUpiProvider, get_provider
from app_core.repository import TenantRepo
from tests.test_billing import complete
from tests.test_m3_m4_orders import item_ids
from tests.test_payments import deliver, expire_now, pay_first_order, ref_of, state
from tests.test_presence_groups import Phone, fresh_table, staff


async def _gateway_down(*args, **kwargs):
    raise RuntimeError("gateway unavailable")


async def _flagged_after_expiry(http, h):
    r, _, _, _ = await pay_first_order(http)
    o = r.json()
    await expire_now(o)
    assert (await deliver(http, ref_of(o))).json()["result"] == "flagged"
    return o, o["payment"]["id"]


async def _flagged_mismatch(http):
    r, _, _, table = await pay_first_order(http)
    o = r.json()
    assert (await deliver(http, ref_of(o), amount=o["total_paise"] - 100)).json()["result"] == "flagged"
    return o, o["payment"]["id"], table


# ---------------- P1: refunds ----------------
async def test_p1_failed_gateway_refund_leaves_flagged_payment_unrefunded_and_retryable(http, monkeypatch):
    h = await staff(http)
    o, pid = await _flagged_after_expiry(http, h)
    monkeypatch.setattr(MockUpiProvider, "refund", _gateway_down)
    r = await http.post(f"/api/online-payments/{pid}/refund", headers=h, json={"reason": "Order expired"})
    assert r.status_code == 502
    p = await db.online_payments.find_one({"_id": pid})
    assert (p["resolved"], p["refunded_paise"], p.get("refund_pending"), p.get("refunds")) == (False, 0, None, None)
    assert await db.audit_logs.count_documents({"event": "payment_refunded", "meta.payment_id": pid}) == 0
    monkeypatch.undo()
    r = await http.post(f"/api/online-payments/{pid}/refund", headers=h, json={"reason": "Order expired"})
    assert r.status_code == 200 and r.json()["resolved"] and r.json()["refunded_paise"] == o["total_paise"]
    gw = await db.mock_upi_gateway.find_one({"_id": ref_of(o)})
    assert len(gw["refunds"]) == 1  # money went back exactly once


async def test_p1_refund_in_progress_blocks_a_second_refund_and_a_release(http):
    h = await staff(http)
    _, pid, _ = await _flagged_mismatch(http)
    await db.online_payments.update_one({"_id": pid}, {"$set": {"refund_pending": {"key": "k", "amount_paise": 1}}})
    assert (await http.post(f"/api/online-payments/{pid}/refund", headers=h, json={"reason": "x"})).status_code == 409
    assert (await http.post(f"/api/online-payments/{pid}/release", headers=h)).status_code == 409
    assert (await db.online_payments.find_one({"_id": pid}))["resolved"] is False


async def test_p1_release_that_loses_the_order_race_does_not_resolve_the_payment(http):
    h = await staff(http)
    o, pid, _ = await _flagged_mismatch(http)
    await db.orders.update_one({"_id": o["id"]}, {"$set": {"state": "REJECTED"}})  # the order moved on meanwhile
    assert (await http.post(f"/api/online-payments/{pid}/release", headers=h)).status_code == 409
    p = await db.online_payments.find_one({"_id": pid})
    assert p["resolved"] is False and p.get("resolution") is None  # still on billing's list, can be refunded
    assert await state(o["id"]) == ("REJECTED", 0)


async def test_p1_failed_gateway_refund_on_a_bill_leaves_the_bill_unchanged(http, monkeypatch):
    h = await staff(http)
    params, table = await fresh_table(http)
    [paneer] = await item_ids("spice-route", "Paneer Tikka")
    o = (await Phone(http, params, "Asha").order([{"item_id": paneer["_id"], "qty": 1}], pay_first=True)).json()
    await deliver(http, ref_of(o))
    b = (await complete(http, h, table)).json()
    url = f"/api/bills/{b['id']}/payments/0/refunds"
    monkeypatch.setattr(MockUpiProvider, "refund", _gateway_down)
    assert (await http.post(url, headers=h, json={"amount_paise": 5000, "reason": "Cold food"})).status_code == 502
    nb = await db.bills.find_one({"_id": b["id"]})
    assert (nb["paid_paise"], nb["balance_paise"], nb.get("refunds") or []) == (b["paid_paise"], b["balance_paise"], [])
    assert not nb["payments"][0].get("refunded_paise")
    assert (await db.online_payments.find_one({"_id": o["payment"]["id"]}))["refunded_paise"] == 0
    monkeypatch.undo()
    assert (await http.post(url, headers=h, json={"amount_paise": 5000, "reason": "Cold food"})).status_code == 200


# ---------------- P2: a lost compare-and-set re-reads the payment ----------------
async def test_p2_stale_read_during_concurrent_redelivery_still_releases_the_order(http, monkeypatch):
    r, _, _, _ = await pay_first_order(http)
    o = r.json()
    real, fired = TenantRepo.find_one, []

    async def stale(self, coll, extra, sort=None):
        doc = await real(self, coll, extra, sort)
        if coll == "online_payments" and "provider_ref" in extra and doc and doc["status"] == "CREATED" and not fired:
            fired.append(1)  # another delivery of the same event marks it paid right now, then dies
            await db.online_payments.update_one({"_id": doc["_id"]}, {"$set": {"status": "PAID", "received_paise": doc["amount_paise"]}})
        return doc  # this delivery keeps the old (CREATED) copy

    monkeypatch.setattr(TenantRepo, "find_one", stale)
    res = await deliver(http, ref_of(o))
    assert fired and res.status_code == 200
    assert await state(o["id"]) == ("RELEASED", 1)  # before the fix: "ignored", and the paid order stayed stuck


# ---------------- P3: crash recovery and expiry race for flagged payments ----------------
async def test_p3_redelivery_after_a_crash_finishes_an_amount_mismatch_hold(http, monkeypatch):
    r, _, _, _ = await pay_first_order(http)
    o = r.json()
    ref = ref_of(o)
    raw_sig = get_provider().event(ref, SUCCEEDED, o["total_paise"] - 100)  # one short payment, delivered twice
    monkeypatch.setattr(payments, "_flag_order", _gateway_down)  # crash after the payment was flagged
    with pytest.raises(RuntimeError):
        await deliver(http, ref, raw_sig=raw_sig)
    assert await state(o["id"]) == ("PENDING_PAYMENT", 0)
    monkeypatch.undo()
    assert (await deliver(http, ref, raw_sig=raw_sig)).json()["result"] == "flagged"
    od = await db.orders.find_one({"_id": o["id"]})
    assert (od["state"], od["payment_flag"]) == ("PAYMENT_HOLD", "AMOUNT_MISMATCH")
    assert (await deliver(http, ref, raw_sig=raw_sig)).json()["result"] == "duplicate"


async def test_p3_order_expiring_just_after_payment_lands_is_flagged_not_lost(http, monkeypatch):
    h = await staff(http)
    r, _, _, _ = await pay_first_order(http)
    o = r.json()
    real = payments.release_if_ready

    async def sweep_first(repo, order_id):  # the expiry sweep cancels the order a moment after the payment landed
        await db.orders.update_one({"_id": order_id}, {"$set": {"state": "CANCELLED", "payment_status": "EXPIRED",
                                                                "cancel_reason": "Payment not completed in time"}})
        return await real(repo, order_id)

    monkeypatch.setattr(payments, "release_if_ready", sweep_first)
    assert (await deliver(http, ref_of(o))).json()["result"] == "flagged"
    od = await db.orders.find_one({"_id": o["id"]})
    assert (od["state"], od["payment_status"], od["payment_flag"]) == ("CANCELLED", "PAID", "PAID_AFTER_EXPIRY")
    [f] = [f for f in (await http.get("/api/online-payments", headers=h)).json() if f["order_id"] == o["id"]]
    assert f["flag"] == "PAID_AFTER_EXPIRY" and not f["resolved"]  # billing sees it and can refund
    assert await state(o["id"]) == ("CANCELLED", 0)
