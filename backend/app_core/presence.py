"""Presence check (CUS-09, TEN-07, ORD-08) and table groups (CUS-10, CUS-11, ORD-09).

Presence: the server alone decides from the customer's browser location and the tenant's geofence.
Coordinates are used for the distance and dropped; only the result is stored.
Groups: each device at a table is a session member identified by a signed device token
(only its hash is stored). The first device with a verified/confirmed order becomes HOST;
later devices ask to join and are approved by the host, by staff, or with the host's join code.
"""
import hashlib
import math
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import HTTPException

from .config import settings
from .live import broker
from .models import new_id, utcnow
from .repository import TenantRepo

# presence modes and results
OFF, GEOFENCE, STAFF_ALWAYS = "OFF", "GEOFENCE_THEN_STAFF", "STAFF_ALWAYS"
DEFAULT_MODE, DEFAULT_RADIUS_M, MAX_ACCURACY_M = GEOFENCE, 100, 150
GEO_VERIFIED, STAFF_CONFIRMED, STAFF_REJECTED, AWAITING = "GEO_VERIFIED", "STAFF_CONFIRMED", "STAFF_REJECTED", "AWAITING"
# members
HOST, GUEST = "HOST", "GUEST"
PENDING, APPROVED, DECLINED, REMOVED = "PENDING", "APPROVED", "DECLINED", "REMOVED"
JOIN_CODE_MINUTES, MAX_CODE_FAILURES = 10, 5


def aware(d: Optional[datetime]) -> Optional[datetime]:
    return d.replace(tzinfo=timezone.utc) if d and d.tzinfo is None else d


def publish(repo: TenantRepo, what: str) -> None:
    """Staff queue / host banner changed. No counter_id, so counter staff never receive it."""
    broker.publish(repo.tenant_id, {"type": "presence", "what": what, "counter_id": None})


# ---------------- presence ----------------
def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle (haversine) distance in metres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(a))


def presence_for(tenant: dict, member: Optional[dict], location) -> Optional[str]:
    """None = check is off; GEO_VERIFIED / STAFF_CONFIRMED = go to counters; AWAITING = staff must confirm.
    Raises 403 when the customer is clearly outside the radius. Client claims are never read."""
    mode = tenant.get("presence_mode", DEFAULT_MODE)
    if mode == OFF:
        return None
    if member and member.get("presence"):  # this device already passed in this session
        return member["presence"]
    if mode == STAFF_ALWAYS:
        return AWAITING
    lat, lng = tenant.get("latitude"), tenant.get("longitude")
    if location is None or lat is None or lng is None:
        return AWAITING
    d = distance_m(lat, lng, location.latitude, location.longitude)
    radius = tenant.get("presence_radius_m", DEFAULT_RADIUS_M)
    if location.accuracy_m <= MAX_ACCURACY_M and d <= radius:
        return GEO_VERIFIED
    if d - location.accuracy_m > radius:
        raise HTTPException(status_code=403, detail={
            "code": "outside", "message": f"It looks like you're not at {tenant['name']} right now. Please order from your table."})
    return AWAITING


# ---------------- device tokens ----------------
def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def device_token(tenant_id: str, session: dict, member_id: str) -> str:
    """Deterministic (no iat), so a replayed request gets the same token back."""
    exp = int((aware(session["expires_at"]) + timedelta(days=1)).timestamp())
    claims = {"typ": "device", "tid": tenant_id, "sid": session["_id"], "mid": member_id, "exp": exp}
    return jwt.encode(claims, settings.jwt_secret, algorithm=settings.jwt_algorithm)


async def device_member(repo: TenantRepo, session: Optional[dict], token: Optional[str]) -> Optional[dict]:
    """The member behind a device token, only if it was issued for this tenant and this (current) session."""
    if not token or not session:
        return None
    try:
        c = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError:
        return None
    if c.get("typ") != "device" or c.get("tid") != repo.tenant_id or c.get("sid") != session["_id"]:
        return None
    return await repo.find_one("session_members", {"_id": c.get("mid"), "session_id": session["_id"], "token_hash": hash_token(token)})


async def new_member(repo: TenantRepo, session: dict, name: str, status: str) -> tuple[dict, str]:
    mid, now = new_id(), utcnow()
    token = device_token(repo.tenant_id, session, mid)
    doc = {"_id": mid, "session_id": session["_id"], "table_number": session["table_number"], "name": name,
           "role": GUEST, "status": status, "token_hash": hash_token(token), "presence": None,
           "requested_at": now if status == PENDING else None, "code_failures": 0, "last_seen_at": now, "created_at": now}
    return await repo.insert("session_members", doc), token


async def on_released(repo: TenantRepo, session_id: str, member: dict, presence: Optional[str]) -> None:
    """After a member's order reaches the counters: remember the presence result; first one becomes HOST."""
    if presence in (GEO_VERIFIED, STAFF_CONFIRMED) and not member.get("presence"):
        await repo.update("session_members", member["_id"], {"presence": presence})
    if await repo.update_where("table_sessions", session_id, {"host_member_id": None}, {"host_member_id": member["_id"]}):
        await repo.update("session_members", member["_id"], {"role": HOST, "status": APPROVED})


# ---------------- joining ----------------
BLOCKED = {
    PENDING: "Waiting for approval to order at this table.",
    DECLINED: "Your request to join this table was declined. Please ask the staff.",
    REMOVED: "You were removed from this table. Please ask the staff.",
}


def blocked(status: str) -> HTTPException:
    return HTTPException(status_code=403, detail={"code": status.lower(), "message": BLOCKED[status]})


async def request_join(repo: TenantRepo, session: dict, member: Optional[dict], name: str) -> tuple[dict, Optional[str]]:
    if not session.get("host_member_id"):
        raise HTTPException(status_code=409, detail="Nobody has ordered at this table yet. You can order directly.")
    if member:
        if member["status"] in (DECLINED, REMOVED):
            raise blocked(member["status"])  # can't re-request; staff can still approve
        return member, None
    base = {"session_id": session["_id"]}
    if await repo.count("session_members", {**base, "status": PENDING}) >= settings.group_max_pending:
        raise HTTPException(status_code=429, detail="Too many people are waiting to join this table. Please ask the staff.")
    if await repo.count("session_members", {**base, "status": {"$in": [PENDING, APPROVED]}}) >= settings.group_max_members:
        raise HTTPException(status_code=409, detail="This table is full. Please ask the staff.")
    m, token = await new_member(repo, session, name, PENDING)
    publish(repo, "join_requested")
    return m, token


async def decide(repo: TenantRepo, member_id: str, approve: bool, by: str, scope: Optional[dict] = None) -> tuple[dict, bool]:
    """Approve/decline a join request once. Returns (member, already_handled). Staff may approve a declined device."""
    froms = [PENDING, DECLINED] if (approve and by == "staff") else [PENDING]
    m = await repo.update_where("session_members", member_id, {**(scope or {}), "status": {"$in": froms}},
                                {"status": APPROVED if approve else DECLINED, "decided_by": by, "decided_at": utcnow()})
    if m:
        publish(repo, "join_decided")
        return m, False
    cur = await repo.find_one("session_members", {**(scope or {}), "_id": member_id})
    if not cur:
        raise HTTPException(status_code=404, detail="Request not found")
    return cur, True


async def new_join_code(repo: TenantRepo, session: dict) -> tuple[str, datetime]:
    code = f"{secrets.randbelow(10_000):04d}"
    expires = utcnow() + timedelta(minutes=JOIN_CODE_MINUTES)
    await repo.update("table_sessions", session["_id"], {"join_code_hash": hash_token(f"{session['_id']}:{code}"), "join_code_expires_at": expires})
    return code, expires


async def submit_code(repo: TenantRepo, session: dict, member: dict, code: str) -> dict:
    if member["status"] == APPROVED:
        return member
    if member["status"] != PENDING:
        raise blocked(member["status"])
    if member.get("code_failures", 0) >= MAX_CODE_FAILURES:
        raise HTTPException(status_code=423, detail="Too many wrong codes. Wait for the host or staff to approve you.")
    valid = await repo.find_one("table_sessions", {"_id": session["_id"], "join_code_hash": hash_token(f"{session['_id']}:{code}"),
                                                   "join_code_expires_at": {"$gt": utcnow()}})
    if valid:
        return (await decide(repo, member["_id"], True, "code", {"session_id": session["_id"]}))[0]
    m = await repo.increment("session_members", member["_id"], "code_failures")
    left = MAX_CODE_FAILURES - m["code_failures"]
    raise HTTPException(status_code=423 if left <= 0 else 403,
                        detail="Too many wrong codes. Wait for the host or staff to approve you." if left <= 0
                        else f"That code didn't work (or has expired). {left} {'try' if left == 1 else 'tries'} left.")


async def remove_member(repo: TenantRepo, session: dict, member_id: str) -> dict:
    m = await repo.update_where("session_members", member_id, {"session_id": session["_id"], "role": GUEST, "status": {"$in": [PENDING, APPROVED]}},
                                {"status": REMOVED, "decided_at": utcnow()})
    if not m:
        raise HTTPException(status_code=404, detail="Guest not found")
    publish(repo, "member_removed")
    return m


async def set_host(repo: TenantRepo, session: dict, member_id: str) -> dict:
    m = await repo.find_one("session_members", {"_id": member_id, "session_id": session["_id"], "status": APPROVED})
    if not m:
        raise HTTPException(status_code=422, detail="Only an approved member of this table can be host")
    if session.get("host_member_id") and session["host_member_id"] != member_id:
        await repo.update("session_members", session["host_member_id"], {"role": GUEST})
    await repo.update("table_sessions", session["_id"], {"host_member_id": member_id})
    publish(repo, "host_changed")
    return await repo.update("session_members", member_id, {"role": HOST})


async def escalated_requests(repo: TenantRepo) -> list[dict]:
    """Join requests the staff queue shows: waiting > JOIN_ESCALATE_SECONDS, or the host has no open page."""
    pending = await repo.find("session_members", {"status": PENDING}, sort=[("requested_at", 1)])
    if not pending:
        return []
    sessions = {s["_id"]: s for s in await repo.find("table_sessions", {"_id": {"$in": list({m["session_id"] for m in pending})}})}
    hosts = {h["_id"]: h for h in await repo.find("session_members", {"_id": {"$in": [s.get("host_member_id") for s in sessions.values()]}})}
    now = utcnow()
    out = []
    for m in pending:
        s = sessions.get(m["session_id"])
        if not s or s["status"] not in ("open", "expired"):
            continue
        host = hosts.get(s.get("host_member_id"))
        away = not host or aware(host.get("last_seen_at")) <= now - timedelta(seconds=settings.host_away_seconds)
        waited = aware(m["requested_at"]) <= now - timedelta(seconds=settings.join_escalate_seconds)
        if away or waited:
            out.append({**m, "host_name": host["name"] if host else None, "reason": "host_away" if away else "timeout"})
    return out
