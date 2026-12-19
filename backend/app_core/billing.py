"""Billing (BIL-*, PAY-*): complete a table session into one bill exactly once, void + re-issue,
order / item cancellation, counter payments, signed share links. All access through TenantRepo; integer paise."""
import asyncio
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import quote

import jwt
from fastapi import HTTPException

from .config import settings
from .models import new_id, utcnow
from .money import allocate, format_inr, percent_bps, round_to_rupee
from .orders import AWAITING, PAYMENT_HOLD, PENDING_PAYMENT, RELEASED, state_of
from .payment_provider import get_provider
from .repository import TenantRepo
from .themes import resolve as resolve_theme

ISSUED, VOID = "ISSUED", "VOID"
CANCELLED = "CANCELLED"
BILLABLE_SESSION = ["open", "expired", "correcting"]  # "closed" = has its live bill


def actor(repo: TenantRepo) -> Optional[str]:
    return repo.p.email if repo.p else None


# ---------------- maths ----------------
def compute_bill(orders: list[dict], service_bps: int, service_taxable: bool = False) -> dict:
    """Merge released orders: itemised lines (GST per line, as charged on the order), GST per rate,
    service charge on the pre-tax item subtotal, round-off to the rupee, and per-person shares that add up
    exactly to the total. If `service_taxable`, GST is charged on the service charge at the highest GST rate
    of the billed items (D-39); otherwise the service charge is not taxed (D-32)."""
    lines = []
    for o in orders:
        if state_of(o) != RELEASED:
            continue
        for ln in o["lines"]:
            if ln.get("cancelled"):
                continue
            lines.append({"order_number": o["number"], "name": ln["name"], "qty": ln["qty"], "price_paise": ln["price_paise"],
                          "tax_rate": ln["tax_rate"], "subtotal_paise": ln["subtotal_paise"], "tax_paise": ln["tax_paise"],
                          "total_paise": ln["total_paise"], "member_id": o.get("member_id"), "member_name": o.get("member_name")})
    sub = sum(ln["subtotal_paise"] for ln in lines)
    tax = sum(ln["tax_paise"] for ln in lines)
    rates: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    for ln in lines:
        rates[ln["tax_rate"]][0] += ln["subtotal_paise"]
        rates[ln["tax_rate"]][1] += ln["tax_paise"]
    service = percent_bps(sub, service_bps)
    svc_rate = max((ln["tax_rate"] for ln in lines), default=0) if service_taxable else 0
    svc_tax = percent_bps(service, svc_rate * 100)
    raw = sub + tax + service + svc_tax
    total = round_to_rupee(raw)
    round_off = total - raw

    people: dict[Optional[str], dict] = {}
    for ln in lines:
        p = people.setdefault(ln["member_id"], {"member_id": ln["member_id"], "name": ln["member_name"] or "Table",
                                                "items_paise": 0, "_sub": 0})
        p["items_paise"] += ln["total_paise"]
        p["_sub"] += ln["subtotal_paise"]
    plist = list(people.values())
    svc = allocate(service, [p["_sub"] for p in plist])
    svt = allocate(svc_tax, svc)
    rnd = allocate(round_off, [p["items_paise"] for p in plist])
    for p, s, st, r in zip(plist, svc, svt, rnd):
        del p["_sub"]
        p.update(service_charge_paise=s, service_charge_tax_paise=st, round_off_paise=r, total_paise=p["items_paise"] + s + st + r)
    return {"lines": lines, "tax_breakdown": [{"rate": r, "taxable_paise": v[0], "tax_paise": v[1]} for r, v in sorted(rates.items())],
            "items_subtotal_paise": sub, "tax_paise": tax, "service_charge_bps": service_bps, "service_charge_paise": service,
            "service_charge_taxable": service_taxable, "service_charge_tax_rate": svc_rate, "service_charge_tax_paise": svc_tax,
            "round_off_paise": round_off, "total_paise": total, "per_person": plist}


# ---------------- complete (exactly once) ----------------
async def complete_session(repo: TenantRepo, session_id: str) -> tuple[dict, bool]:
    """Returns (bill, created). The session is claimed with a compare-and-set lock first, so double clicks
    and simultaneous users get the same single bill; a unique index allows one ISSUED bill per session."""
    s = await repo.get("table_sessions", session_id)
    if not s:
        raise HTTPException(status_code=404, detail="Session not found")
    live = await repo.find_one("bills", {"session_id": session_id, "status": ISSUED})
    if live:
        return live, False
    if await repo.count("orders", {"session_id": session_id, "state": AWAITING}):
        raise HTTPException(status_code=409, detail="Confirm or reject the orders waiting for confirmation first.")
    if await repo.count("orders", {"session_id": session_id, "state": {"$in": [PENDING_PAYMENT, PAYMENT_HOLD]}}):
        raise HTTPException(status_code=409, detail="A UPI payment is still in progress or flagged on this table. Wait for it, or resolve the flag first.")
    claimed = await repo.update_where("table_sessions", session_id, {"status": {"$in": BILLABLE_SESSION}, "billing_lock": None},
                                      {"billing_lock": utcnow()})
    if not claimed:
        return await _wait_for_bill(repo, session_id), False
    try:
        orders = await repo.find("orders", {"session_id": session_id, "state": RELEASED}, sort=[("number", 1)])
        tenant = await repo.get_tenant()
        calc = compute_bill(orders, tenant.get("service_charge_bps", 0), bool(tenant.get("service_charge_taxable")))
        if not calc["lines"]:
            raise HTTPException(status_code=409, detail="Nothing to bill on this table.")
    except HTTPException:
        await repo.update("table_sessions", session_id, {"billing_lock": None})
        raise
    prev = await repo.find_one("bills", {"session_id": session_id, "status": VOID}, sort=[("number", -1)])
    payments = list(prev["payments"]) if prev else []  # payments already taken move to the corrected bill
    payments += await _prepaid(repo, session_id, [o["_id"] for o in orders], {p.get("online_payment_id") for p in payments})
    paid = sum(p["amount_paise"] - p.get("refunded_paise", 0) for p in payments)
    for person in calc["per_person"]:  # PAY-06: what each person already paid online
        person["prepaid_paise"] = sum(p["amount_paise"] - p.get("refunded_paise", 0) for p in payments
                                      if p.get("online_payment_id") and p.get("member_id") == person["member_id"])
    theme = await resolve_theme(tenant)
    [number] = await repo.next_numbers("bill")
    bill = {"_id": new_id(), "number": number, "session_id": session_id, "table_number": s["table_number"], "status": ISSUED, **calc,
            "payments": payments, "paid_paise": paid, "balance_paise": calc["total_paise"] - paid,
            "restaurant": {"name": tenant["name"], "logo_key": tenant.get("logo_key"), "primary_color": theme["colors"]["primary"],
                           "theme": {"id": theme["id"], "colors": theme["colors"]}},  # snapshot of the resolved theme
            "issued_at": utcnow(), "issued_by": actor(repo), "replaces_bill_id": prev["_id"] if prev else None, "replaced_by_bill_id": None}
    await repo.insert("bills", bill)
    if prev:
        await repo.update("bills", prev["_id"], {"replaced_by_bill_id": bill["_id"]})
    await repo.update("table_sessions", session_id, {"status": "closed", "closed_at": utcnow(), "billing_lock": None, "bill_id": bill["_id"]})
    await repo.audit("bill_reissued" if prev else "bill_issued", {"bill_id": bill["_id"], "number": number, "total_paise": bill["total_paise"],
                                                                  "replaces_bill_id": bill["replaces_bill_id"]})
    return bill, True


async def _prepaid(repo: TenantRepo, session_id: str, order_ids: list[str], already: set) -> list[dict]:
    """Pay-first UPI payments of this session's released orders, credited on the bill (items + GST paid up front)."""
    found = await repo.find("online_payments", {"session_id": session_id, "status": "PAID", "order_id": {"$in": order_ids}},
                            sort=[("order_number", 1)])
    return [{"method": "UPI_ONLINE", "amount_paise": p["received_paise"] - p["refunded_paise"], "reference": p["provider_ref"],
             "recorded_at": p["paid_at"], "recorded_by": None, "refunded_paise": 0, "online_payment_id": p["_id"],
             "member_id": p["member_id"]} for p in found if p["_id"] not in already and p["received_paise"] > p["refunded_paise"]]


async def _wait_for_bill(repo: TenantRepo, session_id: str) -> dict:
    for _ in range(100):
        live = await repo.find_one("bills", {"session_id": session_id, "status": ISSUED})
        if live:
            return live
        s = await repo.get("table_sessions", session_id)
        if s["status"] not in BILLABLE_SESSION:
            break
        if not s.get("billing_lock"):  # the other request gave up (nothing to bill / error)
            raise HTTPException(status_code=409, detail="Nothing to bill on this table.")
        await asyncio.sleep(0.05)
    raise HTTPException(status_code=409, detail="This table can't be billed right now. Please refresh.")


# ---------------- corrections ----------------
async def void_bill(repo: TenantRepo, bill_id: str, reason: str) -> dict:
    """Bills are never edited. Void (with reason, audited) reopens the session for corrections; completing it again re-issues."""
    b = await repo.update_where("bills", bill_id, {"status": ISSUED},
                                {"status": VOID, "void_reason": reason, "voided_at": utcnow(), "voided_by": actor(repo)})
    if not b:
        if not await repo.get("bills", bill_id):
            raise HTTPException(status_code=404, detail="Bill not found")
        raise HTTPException(status_code=409, detail="This bill is already void.")
    await repo.update("table_sessions", b["session_id"], {"status": "correcting", "billing_lock": None})
    await repo.audit("bill_voided", {"bill_id": bill_id, "number": b["number"], "reason": reason})
    return b


async def _editable_order(repo: TenantRepo, order_id: str) -> dict:
    o = await repo.get("orders", order_id)
    if not o:
        raise HTTPException(status_code=404, detail="Order not found")
    s = await repo.get("table_sessions", o["session_id"])
    if s["status"] not in BILLABLE_SESSION:
        raise HTTPException(status_code=409, detail="This table's bill is issued. Void the bill first to make corrections.")
    return o


async def cancel_order(repo: TenantRepo, order_id: str, reason: str) -> dict:
    await _editable_order(repo, order_id)
    o = await repo.update_where("orders", order_id, {"state": {"$in": [RELEASED, AWAITING]}},
                                {"state": CANCELLED, "cancel_reason": reason, "cancelled_at": utcnow(), "cancelled_by": actor(repo)})
    if not o:
        raise HTTPException(status_code=409, detail="This order can't be cancelled.")
    await repo.update_many("tickets", {"order_id": order_id}, {"cancelled": True})
    await repo.audit("order_cancelled", {"order_id": order_id, "number": o["number"], "reason": reason})
    return o


async def cancel_line(repo: TenantRepo, order_id: str, index: int, reason: str) -> dict:
    o = await _editable_order(repo, order_id)
    if state_of(o) != RELEASED or not 0 <= index < len(o["lines"]):
        raise HTTPException(status_code=404, detail="Item not found")
    o = await repo.update_where("orders", order_id, {"state": RELEASED, f"lines.{index}.cancelled": {"$ne": True}},
                                {f"lines.{index}.cancelled": True, f"lines.{index}.cancel_reason": reason})
    if not o:
        raise HTTPException(status_code=409, detail="This item is already cancelled.")
    live = [ln for ln in o["lines"] if not ln.get("cancelled")]
    fields = {k: sum(ln[k] for ln in live) for k in ("subtotal_paise", "tax_paise", "total_paise")}
    if not live:
        fields.update(state=CANCELLED, cancel_reason=reason)
    o = await repo.update("orders", order_id, fields)
    line = o["lines"][index]  # mark it on that counter's ticket too (same position among that counter's lines)
    pos = sum(1 for ln in o["lines"][:index] if ln["counter_id"] == line["counter_id"])
    t = await repo.find_one("tickets", {"order_id": order_id, "counter_id": line["counter_id"]})
    if t:
        await repo.update("tickets", t["_id"], {f"lines.{pos}.cancelled": True, **({"cancelled": True} if not live else {})})
    await repo.audit("order_item_cancelled", {"order_id": order_id, "number": o["number"], "item": line["name"], "qty": line["qty"], "reason": reason})
    return o


# ---------------- payments ----------------
async def add_payment(repo: TenantRepo, bill_id: str, method: str, amount: int, reference: str) -> dict:
    """Counter payment (PAY-*): never more than the balance; paid and balance move together atomically."""
    pay = {"method": method, "amount_paise": amount, "reference": reference, "recorded_at": utcnow(), "recorded_by": actor(repo), "refunded_paise": 0}
    b = await repo.modify("bills", bill_id, {"status": ISSUED, "balance_paise": {"$gte": amount}},
                          {"$inc": {"paid_paise": amount, "balance_paise": -amount}, "$push": {"payments": pay}})
    if not b:
        cur = await repo.get("bills", bill_id)
        if not cur:
            raise HTTPException(status_code=404, detail="Bill not found")
        if cur["status"] != ISSUED:
            raise HTTPException(status_code=409, detail="This bill is void. Record payments on the re-issued bill.")
        raise HTTPException(status_code=422, detail=f"That's more than the balance of {format_inr(cur['balance_paise'])}.")
    await repo.audit("payment_recorded", {"bill_id": bill_id, "number": b["number"], "method": method, "amount_paise": amount})
    return b


async def refund_payment(repo: TenantRepo, bill_id: str, index: int, amount: int, reason: str) -> dict:
    """PAY-07: refund (part of) one payment on a live bill, with a reason. Paid goes down, balance up; audit-logged."""
    b = await repo.get("bills", bill_id)
    if not b:
        raise HTTPException(status_code=404, detail="Bill not found")
    if b["status"] != ISSUED:
        raise HTTPException(status_code=409, detail="This bill is void. Refund on the re-issued bill.")
    if not 0 <= index < len(b["payments"]):
        raise HTTPException(status_code=404, detail="Payment not found")
    pay = b["payments"][index]
    done = pay.get("refunded_paise")
    if amount > pay["amount_paise"] - (done or 0):
        raise HTTPException(status_code=422, detail=f"That's more than the refundable {format_inr(pay['amount_paise'] - (done or 0))}.")
    rec = {"id": new_id(), "payment_index": index, "amount_paise": amount, "reason": reason, "at": utcnow(), "by": actor(repo)}
    nb = await repo.modify("bills", bill_id, {"status": ISSUED, f"payments.{index}.refunded_paise": done},
                           {"$inc": {"paid_paise": -amount, "balance_paise": amount, f"payments.{index}.refunded_paise": amount},
                            "$push": {"refunds": rec}})
    if not nb:
        raise HTTPException(status_code=409, detail="This bill just changed. Please refresh and try again.")
    if pay.get("online_payment_id"):  # pay-first UPI: refund through the provider too
        try:
            await get_provider().refund(pay["reference"], amount)
        except Exception:  # the gateway refused: undo the bill change, so the bill never shows money that wasn't returned
            await repo.modify("bills", bill_id, {"refunds.id": rec["id"]},
                              {"$inc": {"paid_paise": amount, "balance_paise": -amount, f"payments.{index}.refunded_paise": -amount},
                               "$pull": {"refunds": {"id": rec["id"]}}})
            raise HTTPException(status_code=502, detail="The refund didn't go through, so nothing was refunded. Please try again.")
        await repo.increment("online_payments", pay["online_payment_id"], "refunded_paise", amount)
    await repo.audit("payment_refunded", {"bill_id": bill_id, "number": b["number"], "method": pay["method"], "amount_paise": amount, "reason": reason})
    return nb


# ---------------- share links ----------------
def sign_link(tenant_id: str, bill_id: str, ttl: timedelta) -> tuple[str, datetime]:
    exp = datetime.now(timezone.utc) + ttl
    token = jwt.encode({"typ": "bill", "tid": tenant_id, "bid": bill_id, "exp": int(exp.timestamp()), "jti": new_id()},
                       settings.jwt_secret, algorithm=settings.jwt_algorithm)
    return token, exp


def read_link(token: str) -> Optional[dict]:
    """Claims for a valid link, {"expired": True} for an expired one, None for anything else."""
    try:
        c = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.ExpiredSignatureError:
        return {"expired": True}
    except jwt.PyJWTError:
        return None
    return c if c.get("typ") == "bill" else None


def share_links(bill: dict, url: str, phone: Optional[str]) -> dict:
    text = (f"Your bill #{bill['number']} from {bill['restaurant']['name']} (Table {bill['table_number']}): "
            f"{format_inr(bill['total_paise'])}. View or download: {url}")
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if len(digits) == 10:
        digits = "91" + digits  # Indian mobile without country code
    return {"text": text, "whatsapp_url": f"https://wa.me/{digits}?text={quote(text)}",
            "sms_url": f"sms:{('+' + digits) if digits else ''}?&body={quote(text)}"}
