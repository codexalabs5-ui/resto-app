"""Pay-first UPI orders (PAY-01..07) through the PaymentProvider interface.

A pay-first order starts PENDING_PAYMENT and reaches the counters only when BOTH hold: a signature-verified
webhook confirmed the payment, AND the presence check passed (verified or staff-confirmed) with the member approved.
Webhooks are idempotent (one `payment_events` row per provider event id) and need no customer page.
Unpaid orders expire after the tenant's payment_expiry_minutes; a payment that arrives later is flagged, never released.
"""
from datetime import timedelta
from typing import Optional

from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError

from . import presence as P
from .models import new_id, utcnow
from .orders import CANCELLED, PAYMENT_HOLD, PENDING_PAYMENT, RELEASED, release_if_ready, release_tickets
from .payment_provider import FAILED_EVENT, SUCCEEDED, PaymentProvider, get_provider
from .repository import PublicRepo, TenantRepo

CREATED, PAID, FAILED, EXPIRED, SUPERSEDED = "CREATED", "PAID", "FAILED", "EXPIRED", "SUPERSEDED"
AMOUNT_MISMATCH, PAID_AFTER_EXPIRY, PAID_AFTER_FAILURE, ORDER_REJECTED = "AMOUNT_MISMATCH", "PAID_AFTER_EXPIRY", "PAID_AFTER_FAILURE", "ORDER_REJECTED"
PAID_OLD_ATTEMPT = "PAID_OLD_ATTEMPT"  # an earlier (replaced) attempt was paid too: possible double payment
LATE_FLAG = {EXPIRED: PAID_AFTER_EXPIRY, FAILED: PAID_AFTER_FAILURE, SUPERSEDED: PAID_OLD_ATTEMPT}
DEFAULT_EXPIRY_MINUTES = 10


def expiry_minutes(tenant: dict) -> int:
    return tenant.get("payment_expiry_minutes") or DEFAULT_EXPIRY_MINUTES


async def start_payment(repo: TenantRepo, tenant: dict, table: dict, order: dict, attempt: int = 1, retry_key: Optional[str] = None) -> dict:
    """Creates the provider payment for an order's items + GST (service charge and round-off are settled at billing)."""
    prov = get_provider()
    return_url = f"/r/{tenant['slug']}/orders?t={table['qr_token']}"
    created = await prov.create_payment(order["payment_id"], order["total_paise"], return_url)
    now = utcnow()
    pay = {"_id": order["payment_id"], "order_id": order["_id"], "order_number": order["number"], "session_id": order["session_id"],
           "table_number": order["table_number"], "member_id": order["member_id"], "member_name": order["member_name"],
           "amount_paise": order["total_paise"], "provider": prov.name, **created, "status": CREATED, "flag": None, "resolved": False,
           "received_paise": 0, "refunded_paise": 0, "created_at": now, "expires_at": order["payment_expires_at"],
           "attempt": attempt, "retry_key": retry_key}
    return await repo.insert("online_payments", pay)


def expires_at(tenant: dict):
    return utcnow() + timedelta(minutes=expiry_minutes(tenant))


async def expire_unpaid(repo: TenantRepo) -> None:
    """Abandoned / failed payments: past the order's payment expiry the open attempt is EXPIRED and the order
    CANCELLED (never deleted). Runs from the background sweep (sweep.py) and before reads / webhooks."""
    now = utcnow()
    for p in await repo.find("online_payments", {"status": CREATED, "expires_at": {"$lte": now}}):
        await repo.update_where("online_payments", p["_id"], {"status": CREATED}, {"status": EXPIRED})
    for o in await repo.find("orders", {"state": PENDING_PAYMENT, "payment_expires_at": {"$lte": now}}):
        if await repo.update_where("orders", o["_id"], {"state": PENDING_PAYMENT},
                                   {"state": CANCELLED, "payment_status": EXPIRED if o.get("payment_status") == CREATED else o.get("payment_status"),
                                    "cancel_reason": "Payment not completed in time", "cancelled_at": now}):
            P.publish(repo, "payment_expired")


async def retry_payment(repo: TenantRepo, tenant: dict, table: dict, order_id: str, member_id: str, key: str) -> dict:
    """PAY retry: a new payment attempt on the SAME order after a failed or abandoned one, until the order expires.
    Idempotent per client key; the previous open attempt is superseded (a late success on it is flagged)."""
    await expire_unpaid(repo)
    o = await repo.find_one("orders", {"_id": order_id, "member_id": member_id})
    if not o or not o.get("pay_first"):
        raise HTTPException(status_code=404, detail="Order not found")
    replay = await repo.find_one("online_payments", {"order_id": order_id, "retry_key": key})
    if replay:
        return replay
    if o["state"] != PENDING_PAYMENT:
        detail = "This order expired. Please place a new order." if o["state"] == CANCELLED else "This order is already paid."
        raise HTTPException(status_code=409, detail=detail)
    attempt = o.get("payment_attempt", 1)
    claimed = await repo.update_where("orders", order_id, {"state": PENDING_PAYMENT, "payment_status": {"$in": [CREATED, FAILED]},
                                                           "payment_attempt": o.get("payment_attempt")},
                                      {"payment_attempt": attempt + 1, "payment_id": new_id(), "payment_status": CREATED})
    if not claimed:
        raise HTTPException(status_code=409, detail="This payment just changed. Please refresh.")
    await repo.update_where("online_payments", o["payment_id"], {"status": CREATED}, {"status": SUPERSEDED})
    pay = await start_payment(repo, tenant, table, claimed, attempt + 1, key)
    await repo.audit("payment_retried", {"order_id": order_id, "order_number": o["number"], "attempt": attempt + 1})
    return pay


async def handle_webhook(prov: PaymentProvider, raw: bytes, signature: Optional[str]) -> str:
    try:
        ev = prov.verify_webhook(raw, signature)
        ref, kind, event_id = ev["provider_ref"], ev["type"], str(ev["event_id"])
        amount = ev.get("amount_paise")
        if kind == SUCCEEDED and type(amount) is not int:
            raise ValueError("amount must be integer paise")
    except (ValueError, KeyError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid webhook")
    tid = await PublicRepo().payment_tenant(prov.name, ref)
    if not tid:
        raise HTTPException(status_code=404, detail="Unknown payment")
    repo = TenantRepo.for_customer(tid)
    ev_id = new_id()
    try:  # idempotency: each provider event is processed once
        await repo.insert("payment_events", {"_id": ev_id, "provider": prov.name, "event_id": event_id, "type": kind,
                                             "provider_ref": ref, "received_at": utcnow(), "done": False})
    except DuplicateKeyError:
        prior = await repo.find_one("payment_events", {"provider": prov.name, "event_id": event_id})
        if not prior or prior.get("done"):
            return "duplicate"
        ev_id = prior["_id"]  # an earlier delivery crashed part-way: redo it (every step below is compare-and-set)
    result = await _apply_event(repo, prov, ref, kind, amount)
    await repo.update("payment_events", ev_id, {"done": True, "result": result, "processed_at": utcnow()})
    return result


async def _apply_event(repo: TenantRepo, prov: PaymentProvider, ref: str, kind: str, amount) -> str:
    """The state changes for one verified provider event. Safe to run again for the same event."""
    await expire_unpaid(repo)
    pay = await repo.find_one("online_payments", {"provider": prov.name, "provider_ref": ref})
    meta = {"payment_id": pay["_id"], "order_id": pay["order_id"], "order_number": pay["order_number"]}
    if kind == FAILED_EVENT:
        if await repo.update_where("online_payments", pay["_id"], {"status": CREATED}, {"status": FAILED}):
            # the order stays PENDING_PAYMENT so the customer can retry until it expires
            await repo.update_where("orders", pay["order_id"], {"state": PENDING_PAYMENT, "payment_id": pay["_id"]}, {"payment_status": FAILED})
            await repo.audit("payment_failed", meta)
            P.publish(repo, "payment_failed")
        return "failed"
    if kind != SUCCEEDED:
        return "ignored"
    paid = {"status": PAID, "received_paise": amount, "paid_at": utcnow()}
    p = await repo.update_where("online_payments", pay["_id"], {"status": CREATED},
                                {**paid, "flag": AMOUNT_MISMATCH if amount != pay["amount_paise"] else None})
    if not p:
        if pay["status"] == PAID and not pay.get("flag"):
            # Already paid. If an earlier attempt crashed before the order was updated or released, finish the job now.
            await repo.update_where("orders", pay["order_id"], {"state": PENDING_PAYMENT}, {"payment_status": PAID})
            return "paid" if await release_if_ready(repo, pay["order_id"]) else "ignored"
        late = LATE_FLAG.get(pay["status"])
        if late and await repo.update_where("online_payments", pay["_id"], {"status": pay["status"]}, {**paid, "flag": late}):
            o = await repo.get("orders", pay["order_id"])
            hold = {"state": PAYMENT_HOLD} if o["state"] == PENDING_PAYMENT else {}  # never released automatically
            await repo.update("orders", pay["order_id"], {**hold, "payment_status": PAID, "payment_flag": late, "payment_id": pay["_id"]})
            await repo.audit("payment_flagged", {**meta, "flag": late, "amount_paise": amount})
            P.publish(repo, "payment_flagged")
            return "flagged"
        return "ignored"
    if p["flag"]:
        await repo.update_where("orders", p["order_id"], {"state": PENDING_PAYMENT},
                                {"state": PAYMENT_HOLD, "payment_status": PAID, "payment_flag": AMOUNT_MISMATCH})
        await repo.audit("payment_flagged", {**meta, "flag": AMOUNT_MISMATCH, "amount_paise": amount, "expected_paise": p["amount_paise"]})
        P.publish(repo, "payment_flagged")
        return "flagged"
    await repo.update("orders", p["order_id"], {"payment_status": PAID})
    await repo.audit("payment_received", {**meta, "amount_paise": amount})
    await release_if_ready(repo, p["order_id"])
    return "paid"


# ---------------- billing actions on flagged payments ----------------
async def _flagged(repo: TenantRepo, payment_id: str) -> dict:
    p = await repo.find_one("online_payments", {"_id": payment_id, "flag": {"$ne": None}, "resolved": False})
    if not p:
        raise HTTPException(status_code=404, detail="Flagged payment not found")
    return p


async def refund_flagged(repo: TenantRepo, payment_id: str, reason: str) -> dict:
    p = await _flagged(repo, payment_id)
    amount = p["received_paise"] - p["refunded_paise"]
    upd = await repo.modify("online_payments", payment_id, {"resolved": False, "refunded_paise": p["refunded_paise"]},
                            {"$set": {"resolved": True, "resolution": "REFUNDED"}, "$inc": {"refunded_paise": amount},
                             "$push": {"refunds": {"amount_paise": amount, "reason": reason, "at": utcnow(), "by": repo.p.email}}})
    if not upd:
        raise HTTPException(status_code=409, detail="This payment was just handled by someone else.")
    await get_provider().refund(p["provider_ref"], amount)
    await repo.update_where("orders", p["order_id"], {"state": PAYMENT_HOLD}, {"state": CANCELLED, "cancel_reason": f"Refunded: {reason}"})
    await repo.audit("payment_refunded", {"payment_id": payment_id, "order_number": p["order_number"], "amount_paise": amount, "reason": reason})
    return upd


async def release_flagged(repo: TenantRepo, payment_id: str) -> dict:
    """Manual release by billing (the payment is kept and credited on the bill). Never automatic."""
    p = await _flagged(repo, payment_id)
    if p["flag"] == ORDER_REJECTED:
        raise HTTPException(status_code=409, detail="This order was rejected. Refund the payment instead.")
    s = await repo.get("table_sessions", p["session_id"])
    if s["status"] not in ("open", "expired", "correcting"):
        raise HTTPException(status_code=409, detail="This table is already billed. Refund the payment instead.")
    o = await repo.update_where("orders", p["order_id"], {"state": {"$in": [PAYMENT_HOLD, CANCELLED]}},
                                {"state": RELEASED, "presence": P.STAFF_CONFIRMED, "presence_ok": True, "cancel_reason": None, "decided_at": utcnow()})
    if not o or not await repo.update_where("online_payments", payment_id, {"resolved": False}, {"resolved": True, "resolution": "RELEASED"}):
        raise HTTPException(status_code=409, detail="This payment was just handled by someone else.")
    o = await release_tickets(repo, o)
    await P.on_released(repo, o["session_id"], await repo.get("session_members", o["member_id"]), P.STAFF_CONFIRMED)
    await repo.audit("payment_released", {"payment_id": payment_id, "order_number": o["number"], "flag": p["flag"]})
    P.publish(repo, "order_confirmed")
    return o
