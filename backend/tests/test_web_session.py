"""Web session (HttpOnly cookie + CSRF) and bearer coexistence. RELEASE_CHECKLIST D-13.

Also re-checks USR-02/TEN-05 blocking and tenant isolation (USR-04, NFR-01) over the cookie channel.
"""
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from httpx import ASGITransport, AsyncClient

from app_core.auth import SESSION_COOKIE
from app_core.config import settings
from app_core.db import db
from app_core.models import Role
from app_core.seed import _upsert_user
from server import app
from tests.conftest import PASSWORDS, bearer, login, login_as, login_super


@pytest.fixture
async def web(seeded_db):
    # https so the client's cookie jar stores and returns the Secure cookie like a browser.
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://testserver") as c:
        yield c


async def cookie_login(client, email, password, slug):
    r = await client.post("/api/auth/login", json={"email": email, "password": password, "tenant_slug": slug, "mode": "cookie"})
    assert r.status_code == 200, r.text
    return r


async def cookie_login_as(client, who, slug):
    return await cookie_login(client, f"{who}@{slug}.example.com", PASSWORDS[who], slug)


def with_cookie(value: str, **extra) -> dict:
    return {"Cookie": f"{SESSION_COOKIE}={value}", **extra}


def new_user(role="counter_staff"):
    return {"email": f"u{uuid.uuid4().hex[:8]}@spice-route.example.com", "password": "Password1!", "role": role, "name": "Web"}


async def test_cookie_login_sets_hardened_cookie_and_hides_token(web):
    r = await cookie_login_as(web, "owner", "spice-route")
    raw = r.headers["set-cookie"]
    flags = raw.lower()
    assert raw.startswith(f"{SESSION_COOKIE}=")
    for flag in ("httponly", "secure", "samesite=strict", "path=/api", f"max-age={settings.access_token_minutes * 60}"):
        assert flag in flags, f"missing {flag} in {raw}"
    body = r.json()
    assert body["access_token"] is None, "web login must never expose the JWT to page scripts"
    assert body["token_type"] == "cookie" and body["csrf_token"]

    me = await web.get("/api/me")
    assert me.status_code == 200
    assert me.json()["csrf_token"] == body["csrf_token"]


async def test_state_change_without_csrf_token_is_rejected(web):
    csrf = (await cookie_login_as(web, "admin", "spice-route")).json()["csrf_token"]
    assert (await web.post("/api/users", json=new_user())).status_code == 403
    assert (await web.post("/api/users", json=new_user(), headers={"X-CSRF-Token": "wrong"})).status_code == 403
    assert (await web.post("/api/users", json=new_user(), headers={"X-CSRF-Token": ""})).status_code == 403
    ok = await web.post("/api/users", json=new_user(), headers={"X-CSRF-Token": csrf})
    assert ok.status_code == 201, ok.text
    # Reads don't need the CSRF header.
    assert (await web.get("/api/users")).status_code == 200


async def test_bearer_login_still_works_for_native_apps(http):
    r = await http.post("/api/auth/login", json={"email": "admin@spice-route.example.com", "password": "Admin123!", "tenant_slug": "spice-route"})
    assert r.status_code == 200
    assert "set-cookie" not in r.headers
    body = r.json()
    assert body["access_token"] and body["token_type"] == "bearer" and body["csrf_token"] is None
    h = bearer(body["access_token"])
    assert (await http.get("/api/me", headers=h)).json()["csrf_token"] is None
    # Bearer headers aren't sent automatically by browsers, so no CSRF header is required.
    assert (await http.post("/api/users", headers=h, json=new_user())).status_code == 201


async def test_cookie_logout_clears_cookie_and_revokes_session(web, http):
    csrf = (await cookie_login_as(web, "owner", "spice-route")).json()["csrf_token"]
    raw = web.cookies.get(SESSION_COOKIE)
    assert raw

    assert (await web.post("/api/auth/logout")).status_code == 403  # logout is CSRF-protected too
    out = await web.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})
    assert out.status_code == 200
    cleared = out.headers["set-cookie"].lower()
    assert cleared.startswith(f"{SESSION_COOKIE}=") and "max-age=0" in cleared and "path=/api" in cleared
    assert web.cookies.get(SESSION_COOKIE) is None

    # A copy of the old cookie is dead server-side, not just deleted in the browser.
    assert (await http.get("/api/me", headers=with_cookie(raw))).status_code == 401


async def test_bearer_logout_revokes_token(http):
    token = await login_as(http, "billing", "spice-route")
    assert (await http.post("/api/auth/logout", headers=bearer(token))).status_code == 200
    assert (await http.get("/api/me", headers=bearer(token))).status_code == 401
    assert await db.revoked_tokens.count_documents({}) >= 1


async def test_forged_expired_and_cross_channel_cookies_are_rejected(web, http):
    await cookie_login_as(web, "owner", "spice-route")
    raw = web.cookies.get(SESSION_COOKIE)
    claims = jwt.decode(raw, options={"verify_signature": False})

    forged = jwt.encode(claims, "attacker-secret-" * 4, algorithm="HS256")
    assert (await http.get("/api/me", headers=with_cookie(forged))).status_code == 401

    expired = jwt.encode(dict(claims, exp=int((datetime.now(timezone.utc) - timedelta(minutes=1)).timestamp())), settings.jwt_secret, algorithm="HS256")
    assert (await http.get("/api/me", headers=with_cookie(expired))).status_code == 401

    assert (await http.get("/api/me", headers=with_cookie("not-a-jwt"))).status_code == 401
    assert (await http.get("/api/me")).status_code == 401

    # Tokens only work on the channel they were issued for.
    bearer_token = await login_as(http, "owner", "spice-route")
    assert (await http.get("/api/me", headers=with_cookie(bearer_token))).status_code == 401
    assert (await http.get("/api/me", headers=bearer(raw))).status_code == 401


async def test_deactivated_and_suspended_users_blocked_on_next_cookie_request(web, http):
    admin = await login_as(http, "admin", "spice-route")
    temp = new_user()
    uid = (await http.post("/api/users", headers=bearer(admin), json=temp)).json()["id"]
    await cookie_login(web, temp["email"], temp["password"], "spice-route")
    assert (await web.get("/api/me")).status_code == 200
    await http.post(f"/api/users/{uid}/deactivate", headers=bearer(admin))
    assert (await web.get("/api/me")).status_code == 401

    sa = await login_super(http)
    slug = f"cookie-{uuid.uuid4().hex[:6]}"
    t = (await http.post("/api/tenants", headers=bearer(sa), json={"slug": slug, "name": "Cookie Test"})).json()
    await _upsert_user(tenant_id=t["id"], email=f"owner@{slug}.example.com", password="Owner123!", role=Role.OWNER, name="O")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://testserver") as other:
        await cookie_login(other, f"owner@{slug}.example.com", "Owner123!", slug)
        await http.post(f"/api/tenants/{t['id']}/suspend", headers=bearer(sa))
        assert (await other.get("/api/me")).status_code == 403
    await http.post(f"/api/tenants/{t['id']}/reactivate", headers=bearer(sa))


async def test_cookie_session_is_tenant_scoped(web):
    csrf = (await cookie_login_as(web, "owner", "spice-route")).json()["csrf_token"]
    b = await db.tenants.find_one({"slug": "pasta-lane"})
    b_ids = [u["_id"] async for u in db.users.find({"tenant_id": b["_id"]}, {"_id": 1})]
    h = {"X-CSRF-Token": csrf}
    for uid in b_ids:
        assert (await web.get(f"/api/users/{uid}")).status_code == 404
        assert (await web.post(f"/api/users/{uid}/deactivate", headers=h)).status_code == 404
    listed = (await web.get("/api/users")).json()
    assert not {u["id"] for u in listed} & set(b_ids)


async def test_cors_allows_only_configured_origin_with_credentials(http):
    good = settings.cors_origins[0]
    pre = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type,x-csrf-token"}
    r = await http.options("/api/auth/login", headers={"Origin": good, **pre})
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == good  # exact origin, never "*"
    assert r.headers["access-control-allow-credentials"] == "true"

    # The customer pages send X-Device-Token after the first order. If CORS refused it, a diner on a
    # separately hosted web app could order once and then never see the order status again.
    dev = {"Origin": good, "Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "x-device-token"}
    r = await http.options("/api/public/orders?slug=spice-route&t=x", headers=dev)
    assert r.status_code == 200 and "x-device-token" in r.headers["access-control-allow-headers"].lower()

    evil = "https://evil.example"
    r = await http.options("/api/auth/login", headers={"Origin": evil, **pre})
    assert r.status_code == 400
    assert "access-control-allow-origin" not in r.headers
    r = await http.get("/api/", headers={"Origin": evil})
    assert "access-control-allow-origin" not in r.headers
