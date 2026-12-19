"""Pay-later ordering (CUS-*, ORD-*): QR resolve, table sessions, server-side pricing, idempotent placement,
presence check and group membership (presence.py), one master order and one ticket per counter, ticket flow.

All data access goes through TenantRepo. Money is integer paise (money.py).
"""
import asyncio
import hashlib
import json
from datetime import timedelta
from typing import Optional

from fastapi import HTTPException, Request
from pymongo.errors import DuplicateKeyError

from . import presence as P
from .live import broker, ticket_event
from .models import PaymentMode, new_id, utcnow
from .models_orders import PublicOrderIn
from .money import line_subtotal, line_tax
from .ratelimit import check_invalid_budget, record_invalid
from .repository import PublicRepo, TenantRepo

DEFAULT_SESSION_MINUTES = 300  # 5 hours, tenant-configurable
STATUSES = ("new", "preparing", "ready", "served")
NEXT_STATUS = {"new": "preparing", "preparing": "ready", "ready": "served"}  # the only valid transitions
RELEASED, AWAITING, REJECTED, CANCELLED = "RELEASED", "AWAITING_CONFIRMATION", "REJECTED", "CANCELLED"  # order states
PENDING_PAYMENT, PAYMENT_HOLD = "PENDING_PAYMENT", "PAYMENT_HOLD"  # pay-first: unpaid / paid but flagged (never on counters)
PAID = "PAID"
NOT_FOUND = {"code": "not_found", "message": "This table link isn't working. Please scan the QR code on your table again, or ask the staff."}

NOT_LIVE = {"code": "not_accepting_orders",
            "message": "This restaurant isn't taking orders through the QR code right now. Please order with the staff."}


def not_found() -> HTTPException:
    """Same response for unknown restaurant, invalid, rotated or inactive token and suspended tenant (no data leaks)."""
    return HTTPException(status_code=404, detail=NOT_FOUND)


async def resolve(request: Request, slug: str, token: str, lookup: bool = False) -> tuple[dict, dict, TenantRepo]:
    """Failed lookups count against the strict per-IP budget everywhere, but only the lookup endpoint
    (/public/resolve, lookup=True) is blocked by it, so menus, status pages and orders keep working."""
    if lookup:
        check_invalid_budget(request)
    status, tenant, table = await PublicRepo().resolve_table(slug, token)
    if status == "not_live":  # a valid table token, so saying so leaks nothing
        raise HTTPException(status_code=403, detail=NOT_LIVE)
    if status != "ok":
        record_invalid(request)
        raise not_found()
    return tenant, table, TenantRepo.for_customer(tenant["_id"])


def session_minutes(tenant: dict) -> int:
    return tenant.get("session_expiry_minutes") or DEFAULT_SESSION_MINUTES


def state_of(order: dict) -> str:
    return order.get("state", RELEASED)


# ---------------- table sessions ----------------
async def flag_expired(repo: TenantRepo, extra: Optional[dict] = None) -> None:
    """Sessions past their expiry stop taking orders but are kept (status "expired") until billing settles them."""
    now = utcnow()
    await repo.update_many("table_sessions", {"status": "open", "expires_at": {"$lte": now}, **(extra or {})},
                           {"status": "expired", "expired_at": now})


async def current_session(repo: TenantRepo, table: dict) -> Optional[dict]:
    await flag_expired(repo, {"table_id": table["_id"]})
    return await repo.find_one("table_sessions", {"table_id": table["_id"], "status": "open"})


async def open_session(repo: TenantRepo, tenant: dict, table: dict) -> dict:
    """Get or create the table's open session. A partial unique index allows only one open session per table."""
    s = await current_session(repo, table)
    if s:
        return s
    now = utcnow()
    doc = {"_id": new_id(), "table_id": table["_id"], "table_number": table["number"], "status": "open",
           "opened_at": now, "expires_at": now + timedelta(minutes=session_minutes(tenant)), "host_member_id": None}
    try:
        return await repo.insert("table_sessions", doc)
    except DuplicateKeyError:  # a parallel request opened it first
        return await repo.find_one("table_sessions", {"table_id": table["_id"], "status": "open"})


# ---------------- pricing (server-side only) ----------------
async def price_lines(repo: TenantRepo, body: PublicOrderIn) -> list[dict]:
    ids = list({line.item_id for line in body.items})
    items = {d["_id"]: d for d in await repo.find("menu_items", {"_id": {"$in": ids}})}
    if len(items) != len(ids):
        raise HTTPException(status_code=422, detail="Some items are no longer on the menu. Please refresh the menu.")
    sold_out = sorted({items[i]["name"] for i in ids if not items[i].get("available", True)})
    if sold_out:
        raise HTTPException(status_code=409, detail=f"Sold out: {', '.join(sold_out)}. Please remove them from your cart.")
    lines = []
    for line in body.items:
        it = items[line.item_id]
        sub, tax = line_subtotal(it["price_paise"], line.qty), line_tax(it["price_paise"], line.qty, it["tax_rate"])
        lines.append({"item_id": it["_id"], "name": it["name"], "qty": line.qty, "note": line.note, "is_veg": it["is_veg"],
                      "counter_id": it["counter_id"], "price_paise": it["price_paise"], "tax_rate": it["tax_rate"],
                      "subtotal_paise": sub, "tax_paise": tax, "total_paise": sub + tax})
    return lines


def fingerprint(body: PublicOrderIn) -> str:
    return hashlib.sha256(json.dumps([[i.item_id, i.qty, i.note] for i in body.items]).encode()).hexdigest()


# ---------------- placement ----------------
async def place_order(repo: TenantRepo, tenant: dict, table: dict, body: PublicOrderIn,
                      token: Optional[str]) -> tuple[dict, bool, dict, str]:
    """Returns (order, created, member, device_token). The idempotency key is claimed first (unique index),
    so only one of any number of parallel requests with the same key creates the order and reserves numbers."""
    mode = tenant.get("payment_mode", PaymentMode.BOTH.value)
    if mode == PaymentMode.UPI_ONLY.value and not body.pay_first:
        raise HTTPException(status_code=409, detail="This restaurant takes UPI payment before ordering. Please choose Pay now.")
    if mode == PaymentMode.PAY_LATER_ONLY.value and body.pay_first:
        raise HTTPException(status_code=409, detail="This restaurant takes payment at the end of your meal.")
    fp = fingerprint(body)
    claim = {"_id": new_id(), "key": body.idempotency_key, "fingerprint": fp, "order_id": None, "created_at": utcnow()}
    try:
        await repo.insert("idempotency_keys", claim)
    except DuplicateKeyError:
        order = await _replay(repo, body.idempotency_key, fp)
        member = await repo.get("session_members", order["member_id"])
        session = await repo.get("table_sessions", order["session_id"])
        return order, False, member, P.device_token(repo.tenant_id, session, member["_id"])
    try:
        lines = await price_lines(repo, body)
        session = await open_session(repo, tenant, table)
        member = await P.device_member(repo, session, token)
        if member is None:
            if session.get("host_member_id"):
                raise HTTPException(status_code=403, detail={"code": "join_required", "message": "Someone is already hosting this table. Ask to join first."})
            if not body.name:
                raise HTTPException(status_code=422, detail="Please tell us your name.")
        elif member["status"] != P.APPROVED:
            raise P.blocked(member["status"])
        presence = P.presence_for(tenant, member, body.location)  # may reject: clearly outside
    except HTTPException:
        await repo.delete("idempotency_keys", claim["_id"])  # nothing was created; the key can be reused
        raise
    if member is None:  # first order at a table without a host; becomes HOST once released
        member, token = await P.new_member(repo, session, body.name, P.APPROVED)
    else:
        token = P.device_token(repo.tenant_id, session, member["_id"])

    [order_no] = await repo.next_numbers("order")
    released = presence != P.AWAITING and not body.pay_first
    order = {
        "_id": new_id(), "number": order_no, "idempotency_key": body.idempotency_key, "session_id": session["_id"],
        "table_id": table["_id"], "table_number": table["number"], "lines": lines,
        "member_id": member["_id"], "member_name": member["name"],
        "state": RELEASED if released else AWAITING, "presence": presence if released else None,
        "subtotal_paise": sum(line["subtotal_paise"] for line in lines), "tax_paise": sum(line["tax_paise"] for line in lines),
        "total_paise": sum(line["total_paise"] for line in lines), "ticket_ids": [], "created_at": utcnow(),
    }
    if body.pay_first:  # PAY-01..03: held until a verified payment AND presence/approval are both satisfied
        from .payments import CREATED, expires_at, start_payment
        ok = presence != P.AWAITING
        order.update(state=PENDING_PAYMENT, presence=presence if ok else None, presence_ok=ok, pay_first=True,
                     payment_id=new_id(), payment_status=CREATED, payment_expires_at=expires_at(tenant), payment_attempt=1)
        await start_payment(repo, tenant, table, order)
    await repo.insert("orders", order)
    await repo.update("idempotency_keys", claim["_id"], {"order_id": order["_id"]})
    if released:
        order = await release_tickets(repo, order)
        await P.on_released(repo, session["_id"], member, presence)
    else:
        P.publish(repo, "order_pending_payment" if body.pay_first else "order_awaiting")
    return order, True, member, token


async def release_if_ready(repo: TenantRepo, order_id: str) -> Optional[dict]:
    """Pay-first: called after a verified payment. Released only if presence is OK and the member is approved;
    otherwise the (paid) order moves to the staff confirmation queue. Compare-and-set, so it happens once."""
    o = await repo.get("orders", order_id)
    member = await repo.get("session_members", o["member_id"])
    approved = bool(member) and member["status"] == P.APPROVED
    paid = {"state": PENDING_PAYMENT, "payment_status": PAID}
    for _ in range(3):  # staff may confirm presence concurrently; retry the other branch
        if approved:
            rel = await repo.update_where("orders", order_id, {**paid, "presence_ok": True}, {"state": RELEASED})
            if rel:
                rel = await release_tickets(repo, rel)
                await P.on_released(repo, rel["session_id"], member, rel.get("presence"))
                P.publish(repo, "order_confirmed")
                return rel
        if await repo.update_where("orders", order_id, {**paid, **({"presence_ok": {"$ne": True}} if approved else {})}, {"state": AWAITING}):
            P.publish(repo, "order_awaiting")
            return None
    return None


async def release_tickets(repo: TenantRepo, order: dict) -> dict:
    """Create one ticket per counter for a released order (called exactly once per order)."""
    counter_ids = list(dict.fromkeys(line["counter_id"] for line in order["lines"]))  # first-seen order
    counters = {c["_id"]: c["name"] for c in await repo.find("counters", {"_id": {"$in": counter_ids}})}
    numbers = await repo.next_numbers("ticket", len(counter_ids))
    now = utcnow()
    tickets = [{
        "_id": new_id(), "number": no, "order_id": order["_id"], "order_number": order["number"], "session_id": order["session_id"],
        "table_number": order["table_number"], "counter_id": cid, "counter_name": counters.get(cid, "Counter"), "status": "new",
        "lines": [{k: line[k] for k in ("name", "qty", "note", "is_veg")} for line in order["lines"] if line["counter_id"] == cid],
        "created_at": now, "updated_at": now,
    } for no, cid in zip(numbers, counter_ids)]
    await repo.insert_many("tickets", tickets)
    order = await repo.update("orders", order["_id"], {"ticket_ids": [t["_id"] for t in tickets]})
    for t in tickets:
        broker.publish(repo.tenant_id, ticket_event("ticket_created", t))
    return order


async def confirm_order(repo: TenantRepo, order_id: str) -> tuple[dict, bool]:
    """Staff confirm (ORD-08): AWAITING -> RELEASED by compare-and-set, so a double click releases once.
    An unpaid pay-first order is NEVER released here: staff confirmation only records presence; the paid webhook releases it."""
    o = await repo.update_where("orders", order_id, {"state": AWAITING, "payment_status": {"$in": [None, PAID]}},
                                {"state": RELEASED, "presence": P.STAFF_CONFIRMED, "presence_ok": True, "decided_at": utcnow()})
    if not o:
        cur = await repo.get("orders", order_id)
        if not cur:
            raise HTTPException(status_code=404, detail="Order not found")
        if state_of(cur) == PENDING_PAYMENT:
            c = await repo.update_where("orders", order_id, {"state": PENDING_PAYMENT, "presence_ok": {"$ne": True}},
                                        {"presence": P.STAFF_CONFIRMED, "presence_ok": True, "decided_at": utcnow()})
            if c:
                await release_if_ready(repo, order_id)  # acts only if the payment is already confirmed
                P.publish(repo, "order_confirmed")
            return c or cur, c is None
        if state_of(cur) == RELEASED:
            return cur, True
        raise HTTPException(status_code=409, detail="This order was already rejected.")
    o = await release_tickets(repo, o)
    member = await repo.get("session_members", o["member_id"])
    await P.on_released(repo, o["session_id"], member, P.STAFF_CONFIRMED)
    P.publish(repo, "order_confirmed")
    return o, False


async def reject_order(repo: TenantRepo, order_id: str, reason: str) -> tuple[dict, bool]:
    o = await repo.update_where("orders", order_id, {"state": AWAITING},
                                {"state": REJECTED, "presence": P.STAFF_REJECTED, "reject_reason": reason, "decided_at": utcnow()})
    if not o:
        cur = await repo.get("orders", order_id)
        if not cur:
            raise HTTPException(status_code=404, detail="Order not found")
        if state_of(cur) == REJECTED:
            return cur, True
        if state_of(cur) == PENDING_PAYMENT:
            raise HTTPException(status_code=409, detail="This order is waiting for payment. It's cancelled automatically if it isn't paid.")
        raise HTTPException(status_code=409, detail="This order was already confirmed and sent to the counters.")
    if o.get("payment_status") == PAID:  # paid pay-first order rejected: billing must refund it
        await repo.update("online_payments", o["payment_id"], {"flag": "ORDER_REJECTED", "resolved": False})
    P.publish(repo, "order_rejected")
    return o, False


async def _replay(repo: TenantRepo, key: str, fp: str) -> dict:
    """Same key again: return the original order (waiting briefly if the first request is still running)."""
    for _ in range(100):
        claim = await repo.find_one("idempotency_keys", {"key": key})
        if claim and claim["fingerprint"] != fp:
            raise HTTPException(status_code=409, detail="This order key was already used for a different order.")
        if claim and claim["order_id"]:
            order = await repo.get("orders", claim["order_id"])
            if order and (state_of(order) != RELEASED or order["ticket_ids"]):
                return order
        if not claim:
            break
        await asyncio.sleep(0.05)
    raise HTTPException(status_code=409, detail="This order is still being placed. Please try again.")


# ---------------- reads ----------------
def order_status(tickets: list[dict]) -> str:
    return min((t["status"] for t in tickets), key=STATUSES.index, default="new")


async def orders_with_tickets(repo: TenantRepo, session_ids: list[str], extra: Optional[dict] = None) -> dict[str, list[dict]]:
    """session_id -> its orders (oldest first), each with "tickets" attached."""
    orders = await repo.find("orders", {"session_id": {"$in": session_ids}, **(extra or {})}, sort=[("number", 1)])
    tickets = await repo.find("tickets", {"order_id": {"$in": [o["_id"] for o in orders]}}, sort=[("number", 1)])
    by_order: dict[str, list[dict]] = {}
    for t in tickets:
        by_order.setdefault(t["order_id"], []).append(t)
    out: dict[str, list[dict]] = {}
    for o in orders:
        o["tickets"] = by_order.get(o["_id"], [])
        out.setdefault(o["session_id"], []).append(o)
    return out


def per_person(orders: list[dict]) -> list[dict]:
    """ORD-09: released-order totals per member (kept for the per-person bill in Milestone 5)."""
    people: dict[str, dict] = {}
    for o in orders:
        if state_of(o) == RELEASED and o.get("member_id"):
            p = people.setdefault(o["member_id"], {"member_id": o["member_id"], "name": o.get("member_name") or "Guest", "total_paise": 0})
            p["total_paise"] += o["total_paise"]
    return list(people.values())


def released_total(orders: list[dict]) -> int:
    return sum(o["total_paise"] for o in orders if state_of(o) == RELEASED)


# ---------------- ticket flow ----------------
async def advance_ticket(repo: TenantRepo, ticket: dict, target: str) -> dict:
    current = ticket["status"]
    if NEXT_STATUS.get(current) != target:
        raise HTTPException(status_code=409, detail=f"A {current} ticket can't be marked {target}.")
    now = utcnow()
    t = await repo.update_where("tickets", ticket["_id"], {"status": current},
                                {"status": target, "updated_at": now, f"{target}_at": now})
    if not t:  # someone else moved it first
        raise HTTPException(status_code=409, detail="This ticket was just updated by someone else. Refreshing.")
    broker.publish(repo.tenant_id, ticket_event("ticket_updated", t))
    return t
