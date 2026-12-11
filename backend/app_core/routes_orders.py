"""Customer ordering (public, by slug + table token + device token) and staff ticket / order / confirmation views.
CUS-01..11, ORD-01..09."""
import asyncio
import json
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from sse_starlette.sse import EventSourceResponse

from . import presence as P
from .auth import require_roles
from .config import settings
from .live import broker, visible_to
from .models import PaymentMode, Principal, Role, utcnow
from .models_menu import out
from .models_orders import (
    CodeIn, CustomerOrders, Decision, HostIn, JoinCodeOut, JoinIn, JoinOut, JoinRequestOut, MemberOut, OrderingSettings,
    OrderingSettingsIn, OrderOut, PaymentBrief, PlacedOrderOut, RetryIn, PublicMenu, PublicOrderIn, QueueOut, RejectIn, SessionOut, TableState,
    TicketBrief, TicketOut, TicketPatch,
)
from .money import line_tax
from .payments import expire_unpaid, expiry_minutes, retry_payment
from .themes import resolve as resolve_theme
from .orders import (
    AWAITING, PENDING_PAYMENT, advance_ticket, confirm_order, current_session, flag_expired, open_session, order_status,
    orders_with_tickets, per_person, place_order, reject_order, released_total, resolve, session_minutes, state_of,
)
from .ratelimit import ip_table_key
from .repository import TenantRepo
from .routes_auth import limiter
from .routes_menu import _counter_scope
from .storage import public_url

router = APIRouter()
Staff = Annotated[Principal, Depends(require_roles(Role.OWNER, Role.ADMIN, Role.BILLING, Role.COUNTER_STAFF))]
Billing = Annotated[Principal, Depends(require_roles(Role.OWNER, Role.ADMIN, Role.BILLING))]
Admin = Annotated[Principal, Depends(require_roles(Role.OWNER, Role.ADMIN))]
Slug = Annotated[str, Query(max_length=60)]
Token = Annotated[str, Query(max_length=64)]
Device = Annotated[Optional[str], Header(alias="X-Device-Token", max_length=1024)]
STREAM_SECONDS = 300  # clients reconnect (and are re-authenticated) every 5 minutes
read_limit = limiter.limit(settings.public_rate_limit, key_func=ip_table_key)
write_limit = limiter.limit(settings.order_rate_limit, key_func=ip_table_key)


def order_out(o: dict, model=OrderOut, **extra) -> OrderOut:
    return out(model, o, status=order_status(o["tickets"]), tickets=[out(TicketBrief, t) for t in o["tickets"]], **extra)


def member_out(m: dict, model=MemberOut, **extra) -> MemberOut:
    return out(model, m, presence_ok=bool(m.get("presence")), code_locked=m.get("code_failures", 0) >= P.MAX_CODE_FAILURES, **extra)


def _table(table: dict) -> dict:
    return {"number": table["number"], "name": table.get("name")}


async def _host(repo: TenantRepo, table: dict, token: Optional[str]) -> tuple[dict, dict]:
    """The caller must be the current HOST of this table's open session (server-side role, never client-claimed)."""
    s = await current_session(repo, table)
    me = await P.device_member(repo, s, token)
    if not me or me["role"] != P.HOST or me["status"] != P.APPROVED or s.get("host_member_id") != me["_id"]:
        raise HTTPException(status_code=403, detail="Only the table host can do this.")
    return s, me


def payment_options(tenant: dict) -> list[str]:
    mode = tenant.get("payment_mode", PaymentMode.BOTH.value)
    return {"UPI_ONLY": ["UPI_NOW"], "PAY_LATER_ONLY": ["PAY_LATER"]}.get(mode, ["UPI_NOW", "PAY_LATER"])


# ---------------- public (customer, no login) ----------------
@router.get("/public/menu", response_model=PublicMenu)
@read_limit
async def public_menu(request: Request, slug: Slug, t: Token):
    tenant, table, repo = await resolve(request, slug, t)
    cats = await repo.find("categories", sort=[("sort_order", 1), ("name_lower", 1)])
    items = await repo.find("menu_items", sort=[("name_lower", 1)])
    return {
        "restaurant": {"name": tenant["name"], "slug": tenant["slug"], "logo_url": public_url(tenant.get("logo_key")),
                       "primary_color": tenant.get("primary_color"), "theme_preset": tenant.get("theme_preset"),
                       "font": tenant.get("font", "system"),
                       "payment_options": payment_options(tenant), "theme": await resolve_theme(tenant)},
        "table": _table(table),
        "categories": [{"id": c["_id"], "name": c["name"]} for c in cats],
        "items": [{**{k: i[k] for k in ("name", "description", "category_id", "price_paise", "tax_rate", "is_veg")},
                   "id": i["_id"], "available": i.get("available", True), "image_url": public_url(i.get("image_key")),
                   "price_with_tax_paise": i["price_paise"] + line_tax(i["price_paise"], 1, i["tax_rate"])} for i in items],
    }


@router.get("/public/session", response_model=TableState)
@read_limit
async def public_session(request: Request, slug: Slug, t: Token, x_device_token: Device = None):
    """What this device may do at this table right now (polled by the customer page)."""
    tenant, table, repo = await resolve(request, slug, t)
    await expire_unpaid(repo)
    s = await current_session(repo, table)
    me = await P.device_member(repo, s, x_device_token)
    if me:
        await repo.update("session_members", me["_id"], {"last_seen_at": utcnow()})
    host = await repo.get("session_members", s["host_member_id"]) if s and s.get("host_member_id") else None
    if me is None:
        blocked = "join_required" if host else None
    else:
        blocked = None if me["status"] == P.APPROVED else me["status"].lower()
    host_view = None
    if me and host and me["_id"] == host["_id"]:
        others = await repo.find("session_members", {"session_id": s["_id"], "_id": {"$ne": me["_id"]}}, sort=[("created_at", 1)])
        code_live = await repo.find_one("table_sessions", {"_id": s["_id"], "join_code_expires_at": {"$gt": utcnow()}})
        host_view = {"pending": [member_out(m) for m in others if m["status"] == P.PENDING],
                     "members": [member_out(m) for m in others if m["status"] != P.PENDING],
                     "join_code_expires_at": code_live["join_code_expires_at"] if code_live else None}
    return {
        "table": _table(table), "session_open": bool(s), "host_name": host["name"] if host else None,
        "me": member_out(me) if me else None,
        "can_order": blocked is None,
        "needs_name": me is None and not host,
        "needs_location": tenant.get("presence_mode", P.DEFAULT_MODE) == P.GEOFENCE and not (me and me.get("presence")),
        "blocked": blocked, "host": host_view,
    }


@router.post("/public/orders", response_model=PlacedOrderOut, status_code=201)
@write_limit
async def public_place_order(request: Request, response: Response, slug: Slug, t: Token, body: PublicOrderIn,
                             x_device_token: Device = None):
    tenant, table, repo = await resolve(request, slug, t)
    order, created, _, token = await place_order(repo, tenant, table, body, x_device_token)
    if not created:
        response.status_code = 200  # idempotent replay: same order as the first request
    order["tickets"] = await repo.find("tickets", {"order_id": order["_id"]}, sort=[("number", 1)])
    pay = await repo.get("online_payments", order["payment_id"]) if order.get("payment_id") else None
    return order_out(order, PlacedOrderOut, device_token=token, payment=payment_brief(pay, order) if pay else None)


def payment_brief(pay: dict, order: Optional[dict]) -> dict:
    return {"id": pay["_id"], "status": pay["status"], "amount_paise": pay["amount_paise"], "redirect_url": pay["redirect_url"],
            "expires_at": pay["expires_at"], "order_state": state_of(order) if order else None, "flag": pay.get("flag")}


@router.post("/public/orders/{order_id}/retry-payment", response_model=PaymentBrief)
@write_limit
async def public_retry_payment(request: Request, order_id: str, slug: Slug, t: Token, body: RetryIn, x_device_token: Device = None):
    """New payment attempt on the same order (after a failed / abandoned one). Only the device that placed it."""
    tenant, table, repo = await resolve(request, slug, t)
    s = await current_session(repo, table)
    me = await P.device_member(repo, s, x_device_token)
    if not me:
        raise HTTPException(status_code=404, detail="Order not found")
    pay = await retry_payment(repo, tenant, table, order_id, me["_id"], body.idempotency_key)
    return payment_brief(pay, await repo.get("orders", order_id))


@router.get("/public/payments/{payment_id}", response_model=PaymentBrief)
@read_limit
async def public_payment(request: Request, payment_id: str, slug: Slug, t: Token, x_device_token: Device = None):
    """The paying device checks its payment (e.g. after returning from UPI). Only a verified webhook marks it paid."""
    _, table, repo = await resolve(request, slug, t)
    await expire_unpaid(repo)
    pay = await repo.get("online_payments", payment_id)
    s = await repo.get("table_sessions", pay["session_id"]) if pay else None
    me = await P.device_member(repo, s, x_device_token) if s and s["table_id"] == table["_id"] else None
    if not me or me["_id"] != pay["member_id"]:
        raise HTTPException(status_code=404, detail="Payment not found")
    return payment_brief(pay, await repo.get("orders", pay["order_id"]))


@router.get("/public/orders", response_model=CustomerOrders)
@read_limit
async def public_orders(request: Request, slug: Slug, t: Token, x_device_token: Device = None):
    """CUS-07 / ORD-09: approved members see every order of the table session, with who ordered what.
    Anyone else only sees their own orders (none, until they order)."""
    _, table, repo = await resolve(request, slug, t)
    await expire_unpaid(repo)
    s = await current_session(repo, table)
    me = await P.device_member(repo, s, x_device_token)
    orders = []
    if s and me:
        scope = {} if me["status"] == P.APPROVED else {"member_id": me["_id"]}
        orders = (await orders_with_tickets(repo, [s["_id"]], scope)).get(s["_id"], [])
    return {"table": _table(table), "session_open": bool(s), "session_total_paise": released_total(orders),
            "per_person": per_person(orders), "orders": [order_out(o) for o in orders]}


@router.post("/public/join", response_model=JoinOut)
@write_limit
async def public_join(request: Request, slug: Slug, t: Token, body: JoinIn, x_device_token: Device = None):
    """CUS-10: ask the host to order at this table. The guest still passes the presence check on ordering."""
    tenant, table, repo = await resolve(request, slug, t)
    s = await open_session(repo, tenant, table)
    me = await P.device_member(repo, s, x_device_token)
    m, token = await P.request_join(repo, s, me, body.name)
    return {"device_token": token, "me": member_out(m)}


@router.post("/public/join/code", response_model=MemberOut)
@write_limit
async def public_join_code(request: Request, slug: Slug, t: Token, body: CodeIn, x_device_token: Device = None):
    _, table, repo = await resolve(request, slug, t)
    s = await current_session(repo, table)
    me = await P.device_member(repo, s, x_device_token)
    if not me:
        raise HTTPException(status_code=403, detail="Ask to join the table first.")
    return member_out(await P.submit_code(repo, s, me, body.code))


@router.post("/public/join-code", response_model=JoinCodeOut)
@write_limit
async def public_new_join_code(request: Request, slug: Slug, t: Token, x_device_token: Device = None):
    _, table, repo = await resolve(request, slug, t)
    s, _ = await _host(repo, table, x_device_token)
    code, expires = await P.new_join_code(repo, s)
    return {"code": code, "expires_at": expires}


@router.post("/public/members/{member_id}/{action}", response_model=Decision)
@write_limit
async def public_member_action(request: Request, member_id: str, action: str, slug: Slug, t: Token, x_device_token: Device = None):
    """Host approves / declines a join request, or removes a guest (their placed orders stay)."""
    if action not in ("approve", "decline", "remove"):
        raise HTTPException(status_code=404, detail="Not found")
    _, table, repo = await resolve(request, slug, t)
    s, host = await _host(repo, table, x_device_token)
    if action == "remove":
        await P.remove_member(repo, s, member_id)
        already = False
    else:
        _, already = await P.decide(repo, member_id, action == "approve", "host", {"session_id": s["_id"]})
    if not already:
        await repo.audit(f"member_{action}d_by_host", {"member_id": member_id, "host_member_id": host["_id"], "table": table["number"]})
    return {"already_handled": already}


# ---------------- staff: tickets (counter dashboard) ----------------
@router.get("/tickets", response_model=list[TicketOut])
async def list_tickets(p: Staff, counter_id: Optional[str] = None):
    """Unserved tickets plus the 20 most recently served. Counter staff only get their own counters."""
    repo = TenantRepo(p)
    scope = _counter_scope(p, "counter_id")
    if counter_id:
        if p.role == Role.COUNTER_STAFF and counter_id not in p.counter_ids:
            return []
        scope = {"counter_id": counter_id}
    scope["cancelled"] = {"$ne": True}  # cancelled orders leave the counter board
    active = await repo.find("tickets", {**scope, "status": {"$ne": "served"}}, sort=[("number", 1)])
    served = (await repo.find("tickets", {**scope, "status": "served"}, sort=[("updated_at", -1)]))[:20]
    return [out(TicketOut, t) for t in active + served]


@router.patch("/tickets/{ticket_id}", response_model=TicketOut)
async def update_ticket(ticket_id: str, body: TicketPatch, p: Staff):
    repo = TenantRepo(p)
    t = await repo.find_one("tickets", {"_id": ticket_id, **_counter_scope(p, "counter_id")})
    if not t:
        raise HTTPException(status_code=404, detail="Ticket not found")
    return out(TicketOut, await advance_ticket(repo, t, body.status))


# ---------------- staff: billing order view ----------------
@router.get("/orders/live", response_model=list[SessionOut])
async def live_orders(p: Billing):
    """Every unbilled table session (open or expired), with its orders, members and per-person totals."""
    repo = TenantRepo(p)
    await flag_expired(repo)
    await expire_unpaid(repo)
    sessions = await repo.find("table_sessions", {"status": {"$in": ["open", "expired", "correcting"]}}, sort=[("table_number", 1), ("opened_at", 1)])
    ids = [s["_id"] for s in sessions]
    by_session = await orders_with_tickets(repo, ids)
    members: dict[str, list] = {}
    for m in await repo.find("session_members", {"session_id": {"$in": ids}}, sort=[("created_at", 1)]):
        members.setdefault(m["session_id"], []).append(member_out(m))
    result = []
    for s in sessions:
        orders = by_session.get(s["_id"], [])
        result.append(out(SessionOut, s, expired=s["status"] == "expired" or bool(s.get("expired_at")), total_paise=released_total(orders), per_person=per_person(orders),
                          members=members.get(s["_id"], []), orders=[order_out(o) for o in orders]))
    return result


# ---------------- staff: confirmation queue (presence + join requests) ----------------
@router.get("/presence/queue", response_model=QueueOut)
async def presence_queue(p: Billing):
    """Orders waiting for staff: presence not confirmed (pay-later or paid pay-first), plus unpaid pay-first orders whose
    presence isn't confirmed yet. Each shows its payment status; confirming an unpaid one never releases it."""
    repo = TenantRepo(p)
    await expire_unpaid(repo)
    awaiting = await repo.find("orders", {"$or": [{"state": AWAITING}, {"state": PENDING_PAYMENT, "presence_ok": False}]}, sort=[("number", 1)])
    for o in awaiting:
        o["tickets"] = []
    return {"orders": [order_out(o) for o in awaiting],
            "join_requests": [member_out(m, JoinRequestOut) for m in await P.escalated_requests(repo)]}


@router.post("/presence/orders/{order_id}/confirm", response_model=Decision)
async def presence_confirm(order_id: str, p: Billing):
    repo = TenantRepo(p)
    o, already = await confirm_order(repo, order_id)
    if not already:
        await repo.audit("order_presence_confirmed", {"order_id": order_id, "order_number": o["number"], "table": o["table_number"]})
    return {"already_handled": already}


@router.post("/presence/orders/{order_id}/reject", response_model=Decision)
async def presence_reject(order_id: str, body: RejectIn, p: Billing):
    repo = TenantRepo(p)
    o, already = await reject_order(repo, order_id, body.reason)
    if not already:
        await repo.audit("order_presence_rejected", {"order_id": order_id, "order_number": o["number"], "reason": body.reason})
    return {"already_handled": already}


@router.post("/presence/members/{member_id}/{action}", response_model=Decision)
async def presence_member_decision(member_id: str, action: str, p: Billing):
    if action not in ("approve", "decline"):
        raise HTTPException(status_code=404, detail="Not found")
    repo = TenantRepo(p)
    m, already = await P.decide(repo, member_id, action == "approve", "staff")
    if not already:
        await repo.audit(f"member_{action}d_by_staff", {"member_id": member_id, "table": m["table_number"]})
    return {"already_handled": already}


@router.post("/presence/sessions/{session_id}/host", response_model=MemberOut)
async def presence_set_host(session_id: str, body: HostIn, p: Billing):
    repo = TenantRepo(p)
    s = await repo.find_one("table_sessions", {"_id": session_id, "status": {"$in": ["open", "expired"]}})
    if not s:
        raise HTTPException(status_code=404, detail="Session not found")
    m = await P.set_host(repo, s, body.member_id)
    await repo.audit("host_reassigned", {"session_id": session_id, "member_id": body.member_id})
    return member_out(m)


# ---------------- staff: live updates (SSE) ----------------
@router.get("/live/stream")
async def live_stream(request: Request, p: Staff):
    """Server-sent events. The payload only says what changed; clients refetch through the normal (scoped) endpoints."""
    async def events():
        with broker.subscribe(p.tenant_id) as q:
            yield {"event": "ready", "data": "{}"}
            loop = asyncio.get_running_loop()
            end = loop.time() + STREAM_SECONDS
            while (left := end - loop.time()) > 0:
                try:
                    ev = await asyncio.wait_for(q.get(), left)
                except TimeoutError:
                    break
                if visible_to(p, ev):
                    yield {"event": ev["type"], "data": json.dumps(ev)}

    return EventSourceResponse(events(), ping=15, headers={"Cache-Control": "no-store"})


# ---------------- ordering settings (TEN-07) ----------------
def _settings_out(t: dict) -> dict:
    return {"session_expiry_minutes": session_minutes(t), "presence_mode": t.get("presence_mode", P.DEFAULT_MODE),
            "presence_radius_m": t.get("presence_radius_m", P.DEFAULT_RADIUS_M), "latitude": t.get("latitude"), "longitude": t.get("longitude"),
            "service_charge_bps": t.get("service_charge_bps", 0), "service_charge_taxable": bool(t.get("service_charge_taxable")),
            "payment_mode": t.get("payment_mode", PaymentMode.BOTH.value), "payment_expiry_minutes": expiry_minutes(t)}


@router.get("/ordering-settings", response_model=OrderingSettings)
async def get_ordering_settings(p: Billing):
    return _settings_out(await TenantRepo(p).get_tenant())


@router.put("/ordering-settings", response_model=OrderingSettings)
async def put_ordering_settings(body: OrderingSettingsIn, p: Admin):
    fields = body.model_dump(exclude_none=True)
    if ("latitude" in fields) != ("longitude" in fields):
        raise HTTPException(status_code=422, detail="Send latitude and longitude together")
    repo = TenantRepo(p)
    t = await repo.update_tenant(fields)
    await repo.audit("ordering_settings_updated", {k: v for k, v in fields.items() if k not in ("latitude", "longitude")})
    return _settings_out(t)
