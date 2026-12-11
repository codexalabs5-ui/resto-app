"""Auth & roles: USR-01, USR-03, USR-04 (RBAC part). Test IDs from the Test Case Outline."""
from datetime import datetime, timedelta, timezone

import jwt

from app_core.config import settings
from tests.conftest import bearer, login, login_as, login_super


async def test_login_each_role_and_me(http):
    """TC-USR-03 (shell data): every seeded role can log in and /me returns its own tenant."""
    for who in ["owner", "admin", "billing", "counter1"]:
        token = await login_as(http, who, "spice-route")
        r = await http.get("/api/me", headers=bearer(token))
        assert r.status_code == 200
        body = r.json()
        assert body["tenant_slug"] == "spice-route"
        assert "password_hash" not in body
    token = await login_super(http)
    me = (await http.get("/api/me", headers=bearer(token))).json()
    assert me["role"] == "platform_super_admin" and me["tenant_id"] is None


async def test_wrong_password_and_unknown_tenant_same_generic_error(http):
    """USR-03: no account / tenant enumeration through error messages."""
    a = await http.post("/api/auth/login", json={"email": "owner@spice-route.example.com", "password": "nope", "tenant_slug": "spice-route"})
    b = await http.post("/api/auth/login", json={"email": "owner@spice-route.example.com", "password": "Owner123!", "tenant_slug": "no-such"})
    c = await http.post("/api/auth/login", json={"email": "ghost@spice-route.example.com", "password": "x", "tenant_slug": "spice-route"})
    assert a.status_code == b.status_code == c.status_code == 401
    assert a.json()["detail"] == b.json()["detail"] == c.json()["detail"]


async def test_tc_usr_04_wrong_password_repeated_is_throttled(http):
    """TC-USR-04: repeated wrong passwords hit the login rate limit (429)."""
    codes = []
    for _ in range(12):
        r = await http.post("/api/auth/login", json={"email": "owner@spice-route.example.com", "password": "bad", "tenant_slug": "spice-route"})
        codes.append(r.status_code)
    assert codes[0] == 401
    assert 429 in codes


async def test_tc_usr_06_session_expiry_tamper_and_logout(http):
    """TC-USR-06: expired / tampered / wrong-audience tokens are rejected; logout works."""
    token = await login_as(http, "owner", "spice-route")
    claims = jwt.decode(token, options={"verify_signature": False})

    expired = dict(claims, exp=int((datetime.now(timezone.utc) - timedelta(minutes=1)).timestamp()))
    r = await http.get("/api/me", headers=bearer(jwt.encode(expired, settings.jwt_secret, algorithm="HS256")))
    assert r.status_code == 401

    r = await http.get("/api/me", headers=bearer(jwt.encode(claims, "wrong-secret-" * 4, algorithm="HS256")))
    assert r.status_code == 401

    wrong_aud = dict(claims, aud="someone-else")
    r = await http.get("/api/me", headers=bearer(jwt.encode(wrong_aud, settings.jwt_secret, algorithm="HS256")))
    assert r.status_code == 401

    assert (await http.get("/api/me")).status_code in (401, 403)  # no token at all
    assert (await http.post("/api/auth/logout", headers=bearer(token))).status_code == 200


async def test_tc_usr_08_counter_and_billing_cannot_call_admin_apis(http):
    """TC-USR-08: counter staff / billing calling admin or platform APIs directly get 403."""
    counter = await login_as(http, "counter1", "spice-route")
    billing = await login_as(http, "billing", "spice-route")
    for token in (counter, billing):
        assert (await http.get("/api/users", headers=bearer(token))).status_code == 403
        assert (await http.post("/api/users", headers=bearer(token), json={"email": "x@y.com", "password": "Password1!", "role": "admin", "name": "X"})).status_code == 403
        assert (await http.get("/api/tenants", headers=bearer(token))).status_code == 403


async def test_tc_usr_01_admin_creates_billing_and_counter_users(http):
    """TC-USR-01: admin creates billing + counter users who can then log in; duplicate email rejected."""
    admin = await login_as(http, "admin", "spice-route")
    for role, email in [("billing", "newbill@spice-route.example.com"), ("counter_staff", "newcounter@spice-route.example.com")]:
        r = await http.post("/api/users", headers=bearer(admin), json={"email": email, "password": "Password1!", "role": role, "name": role})
        assert r.status_code == 201, r.text
        assert r.json()["role"] == role
        await login(http, email, "Password1!", "spice-route")

    dup = await http.post("/api/users", headers=bearer(admin), json={"email": "newbill@spice-route.example.com", "password": "Password1!", "role": "billing", "name": "dup"})
    assert dup.status_code == 409

    # Cannot escalate to platform admin from a tenant.
    esc = await http.post("/api/users", headers=bearer(admin), json={"email": "esc@spice-route.example.com", "password": "Password1!", "role": "platform_super_admin", "name": "esc"})
    assert esc.status_code == 400


async def test_same_email_allowed_in_another_tenant(http):
    """Email is unique per tenant, not globally (users index on tenant_id+email)."""
    owner_b = await login_as(http, "owner", "pasta-lane")
    r = await http.post("/api/users", headers=bearer(owner_b), json={"email": "owner@spice-route.example.com", "password": "Password1!", "role": "admin", "name": "Same email"})
    assert r.status_code == 201
    # Each login resolves only inside its own tenant.
    tok = await login(http, "owner@spice-route.example.com", "Password1!", "pasta-lane")
    assert (await http.get("/api/me", headers=bearer(tok))).json()["tenant_slug"] == "pasta-lane"


async def test_tc_usr_02_deactivate_user_with_active_session(http):
    """TC-USR-02: deactivated user's existing token stops working on the next request."""
    admin = await login_as(http, "admin", "spice-route")
    r = await http.post("/api/users", headers=bearer(admin), json={"email": "temp@spice-route.example.com", "password": "Password1!", "role": "counter_staff", "name": "Temp"})
    uid = r.json()["id"]
    victim = await login(http, "temp@spice-route.example.com", "Password1!", "spice-route")
    assert (await http.get("/api/me", headers=bearer(victim))).status_code == 200

    assert (await http.post(f"/api/users/{uid}/deactivate", headers=bearer(admin))).status_code == 200
    assert (await http.get("/api/me", headers=bearer(victim))).status_code == 401
    r = await http.post("/api/auth/login", json={"email": "temp@spice-route.example.com", "password": "Password1!", "tenant_slug": "spice-route"})
    assert r.status_code == 401
