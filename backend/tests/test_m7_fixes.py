"""Milestone 7 fixes: background expiry sweep, payment retry on the same order, production startup guard."""
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app_core.config import assert_production_safe, production_problems
from app_core.db import db
from app_core.models import utcnow
from app_core.sweep import start_scheduler, sweep_once
from tests.test_payments import deliver, expire_now, pay_first_order, ref_of, state
from app_core.payment_provider import FAILED_EVENT

GOOD = dict(app_env="production", payment_provider="real_upi", mock_upi_dev_page=False,
            mock_upi_webhook_secret="9f2c4e7a1b3d5f60718293a4b5c6d7e8f9a0b1c2", jwt_secret="4d1e8a7c2b9f6e3d0a5c8b1e4f7a2d9c6b3e0f1a",
            email_provider="resend", resend_api_key="re_live_key")


async def test_background_sweep_cancels_expired_orders_and_sessions_without_any_read(http):
    r, _, _, table = await pay_first_order(http)
    o = r.json()
    await expire_now(o)
    s = await db.table_sessions.find_one({"table_id": table["_id"], "status": "open"})
    await db.table_sessions.update_one({"_id": s["_id"]}, {"$set": {"expires_at": utcnow() - timedelta(seconds=1)}})
    await sweep_once()  # what the scheduler runs every EXPIRY_SWEEP_SECONDS; no page or webhook involved
    assert await state(o["id"]) == ("CANCELLED", 0)
    assert (await db.table_sessions.find_one({"_id": s["_id"]}))["status"] == "expired"
    assert (await deliver(http, ref_of(o))).json()["result"] == "flagged"  # paid after expiry: still flagged
    assert (await db.online_payments.find_one({"_id": o["payment"]["id"]}))["flag"] == "PAID_AFTER_EXPIRY"
    assert await state(o["id"]) == ("CANCELLED", 0)


async def test_scheduler_registers_the_sweep_job():
    sched = start_scheduler()
    try:
        job = sched.get_job("expiry_sweep")
        assert job and job.func is sweep_once and job.max_instances == 1
    finally:
        sched.shutdown(wait=False)


async def test_retry_after_failure_and_after_abandon_same_order_idempotent(http):
    r, phone, params, _ = await pay_first_order(http)
    o = r.json()
    await deliver(http, ref_of(o), kind=FAILED_EVENT, amount=o["total_paise"])
    url = f"/api/public/orders/{o['id']}/retry-payment"
    k = {"idempotency_key": "retry-key-0001"}
    a = await http.post(url, params=params, headers=phone.h, json=k)
    b = await http.post(url, params=params, headers=phone.h, json=k)  # same key: same attempt
    assert a.status_code == b.status_code == 200 and a.json()["id"] == b.json()["id"] and a.json()["status"] == "CREATED"
    assert a.json()["id"] != o["payment"]["id"] and await db.orders.count_documents({"_id": o["id"]}) == 1
    # abandoned second attempt -> retry again (third attempt); the abandoned one is superseded
    c = (await http.post(url, params=params, headers=phone.h, json={"idempotency_key": "retry-key-0002"})).json()
    assert (await db.online_payments.find_one({"_id": a.json()["id"]}))["status"] == "SUPERSEDED"
    assert await db.online_payments.count_documents({"order_id": o["id"]}) == 3
    new_ref = c["redirect_url"].rsplit("/", 1)[1]
    assert (await deliver(http, new_ref)).json()["result"] == "paid"
    assert await state(o["id"]) == ("RELEASED", 1)
    # the superseded attempt paying late is flagged (possible double payment), never released twice
    assert (await deliver(http, ref_of({"payment": {"redirect_url": a.json()["redirect_url"]}}))).json()["result"] == "flagged"
    assert await db.tickets.count_documents({"order_id": o["id"]}) == 1
    assert (await http.post(url, params=params, headers=phone.h, json={"idempotency_key": "retry-key-0003"})).status_code == 409  # paid


async def test_retry_refused_after_expiry_and_for_other_devices(http):
    r, phone, params, _ = await pay_first_order(http)
    o = r.json()
    url = f"/api/public/orders/{o['id']}/retry-payment"
    assert (await http.post(url, params=params, json={"idempotency_key": "other-device-1"})).status_code == 404
    await expire_now(o)
    rr = await http.post(url, params=params, headers=phone.h, json={"idempotency_key": "late-retry-01"})
    assert rr.status_code == 409 and "expired" in rr.json()["detail"]


@pytest.mark.parametrize("bad, reason", [
    ({"payment_provider": "mock_upi"}, "mock UPI provider"),
    ({"mock_upi_dev_page": True}, "MOCK_UPI_DEV_PAGE"),
    ({"mock_upi_webhook_secret": "CHANGE_ME_generate_with_openssl_rand_hex_32"}, "webhook secret"),
    ({"jwt_secret": "short"}, "signing secret"),
    ({"email_provider": "console"}, "EMAIL_PROVIDER"),
    ({"resend_api_key": ""}, "RESEND_API_KEY"),
])
def test_production_guard_refuses_unsafe_config(bad, reason):
    s = SimpleNamespace(**{**GOOD, **bad})
    with pytest.raises(RuntimeError, match="Refusing to start"):
        assert_production_safe(s)
    assert any(reason in p for p in production_problems(s))


def test_production_guard_allows_safe_config_and_ignores_development():
    assert_production_safe(SimpleNamespace(**GOOD))
    assert_production_safe(SimpleNamespace(**{**GOOD, "app_env": "development", "payment_provider": "mock_upi", "mock_upi_dev_page": True}))
