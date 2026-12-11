"""A webhook delivery that crashed part-way must be finished when the gateway redelivers the same event.
Regression test for the idempotency record being written before the work was done."""
from app_core import payments
from app_core.db import db
from app_core.payment_provider import SUCCEEDED, get_provider
from tests.test_payments import deliver, pay_first_order, ref_of, state


async def test_redelivery_after_a_crash_still_releases_the_order(http, monkeypatch):
    r, _, _, _ = await pay_first_order(http)
    o = r.json()
    ref = ref_of(o)
    amount = (await db.online_payments.find_one({"provider_ref": ref}))["amount_paise"]
    raw_sig = get_provider().event(ref, SUCCEEDED, amount)  # one event, delivered more than once

    real_release = payments.release_if_ready

    async def crash(*args, **kwargs):
        raise RuntimeError("simulated crash after the payment was marked paid")

    monkeypatch.setattr(payments, "release_if_ready", crash)
    try:
        await deliver(http, ref, raw_sig=raw_sig)  # the server fails; the gateway will retry
    except RuntimeError:
        pass
    assert await state(o["id"]) == ("PENDING_PAYMENT", 0)  # paid, but not released yet

    monkeypatch.setattr(payments, "release_if_ready", real_release)
    again = await deliver(http, ref, raw_sig=raw_sig)  # the gateway redelivers the SAME event
    assert again.status_code == 200
    assert await state(o["id"]) == ("RELEASED", 1)

    third = await deliver(http, ref, raw_sig=raw_sig)  # and once it is done, further copies are ignored
    assert third.json()["result"] == "duplicate"
    assert await state(o["id"]) == ("RELEASED", 1)  # still exactly one ticket set
