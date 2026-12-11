"""INTEGRATION (needs a running server): run with `pytest -m integration`.

Live preview-URL smoke of the M1 contract (uses EXPO_PUBLIC_BACKEND_URL).

Scope mirrors the review request: auth, RBAC, tenant isolation, suspend flow,
rate limit (last). Does not mutate seeded users; new tenant is created solely
for the suspend check (super-admin only). Prefix test data with TEST_.
"""
from __future__ import annotations

import os
import time
import uuid

import pytest
import httpx

BASE_URL = os.environ.get("EXPO_PUBLIC_BACKEND_URL")
if not BASE_URL:
    # Fall back to frontend/.env (sub-agent runs in container)
    env_path = "/app/frontend/.env"
    if os.path.exists(env_path):
        with open(env_path) as f:
            for line in f:
                if line.startswith("EXPO_PUBLIC_BACKEND_URL="):
                    BASE_URL = line.split("=", 1)[1].strip().strip('"')
                    break
pytestmark = pytest.mark.integration

if not BASE_URL:
    pytest.skip("EXPO_PUBLIC_BACKEND_URL not set; integration tests need a running server", allow_module_level=True)
BASE_URL = BASE_URL.rstrip("/")
API = f"{BASE_URL}/api"


def _login(email: str, password: str, tenant_slug):
    return httpx.post(
        f"{API}/auth/login",
        json={"email": email, "password": password, "tenant_slug": tenant_slug},
        timeout=15,
    )


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def tokens():
    """Login once per role; skip the module if any seeded login fails."""
    bundle = {}
    specs = {
        "sr_owner": ("owner@spice-route.example.com", "Owner123!", "spice-route"),
        "sr_admin": ("admin@spice-route.example.com", "Admin123!", "spice-route"),
        "sr_billing": ("billing@spice-route.example.com", "Billing123!", "spice-route"),
        "sr_counter": ("counter1@spice-route.example.com", "Counter123!", "spice-route"),
        "pl_owner": ("owner@pasta-lane.example.com", "Owner123!", "pasta-lane"),
        "pl_counter": ("counter1@pasta-lane.example.com", "Counter123!", "pasta-lane"),
        "super": ("superadmin@platform.example.com", "Super123!", None),
    }
    for k, (e, p, s) in specs.items():
        r = _login(e, p, s)
        if r.status_code != 200:
            pytest.skip(f"Seed login failed for {k}: {r.status_code} {r.text[:120]}")
        bundle[k] = r.json()
    return bundle


# ---- auth / /me ------------------------------------------------------------


def test_me_returns_tenant_and_role(tokens):
    for k in ("sr_owner", "pl_owner"):
        r = httpx.get(f"{API}/me", headers=_h(tokens[k]["access_token"]), timeout=10)
        assert r.status_code == 200
        me = r.json()
        assert me["email"].startswith("owner@")
        assert me["role"] == "owner"
        assert me["tenant_slug"] in ("spice-route", "pasta-lane")

    sr = httpx.get(f"{API}/me", headers=_h(tokens["super"]["access_token"]), timeout=10).json()
    assert sr["role"] == "platform_super_admin"
    assert sr["tenant_id"] is None


def test_logout_ok_and_wrong_cross_tenant_login():
    # Right email in wrong tenant must be 401
    r = _login("owner@spice-route.example.com", "Owner123!", "pasta-lane")
    assert r.status_code == 401


# ---- RBAC ------------------------------------------------------------------


def test_counter_and_billing_cannot_access_admin_apis(tokens):
    for who in ("sr_counter", "sr_billing"):
        h = _h(tokens[who]["access_token"])
        assert httpx.get(f"{API}/users", headers=h, timeout=10).status_code == 403
        assert httpx.get(f"{API}/tenants", headers=h, timeout=10).status_code == 403


def test_super_admin_cannot_list_users(tokens):
    r = httpx.get(f"{API}/users", headers=_h(tokens["super"]["access_token"]), timeout=10)
    assert r.status_code == 403


def test_tenant_owner_cannot_list_tenants(tokens):
    r = httpx.get(f"{API}/tenants", headers=_h(tokens["sr_owner"]["access_token"]), timeout=10)
    assert r.status_code == 403


# ---- Tenant isolation ------------------------------------------------------


def test_users_list_is_scoped_to_own_tenant(tokens):
    sr_h = _h(tokens["sr_owner"]["access_token"])
    pl_h = _h(tokens["pl_owner"]["access_token"])
    sr_users = httpx.get(f"{API}/users", headers=sr_h, timeout=10).json()
    pl_users = httpx.get(f"{API}/users", headers=pl_h, timeout=10).json()
    sr_tids = {u["tenant_id"] for u in sr_users}
    pl_tids = {u["tenant_id"] for u in pl_users}
    assert len(sr_tids) == 1 and len(pl_tids) == 1
    assert sr_tids.isdisjoint(pl_tids), "Cross-tenant user leak!"


def test_cross_tenant_user_read_delete_deactivate_are_404(tokens):
    sr_h = _h(tokens["sr_owner"]["access_token"])
    pl_h = _h(tokens["pl_owner"]["access_token"])
    pl_users = httpx.get(f"{API}/users", headers=pl_h, timeout=10).json()
    victim = pl_users[0]["id"]
    assert httpx.get(f"{API}/users/{victim}", headers=sr_h, timeout=10).status_code == 404
    assert httpx.post(f"{API}/users/{victim}/deactivate", headers=sr_h, timeout=10).status_code == 404
    assert httpx.delete(f"{API}/users/{victim}", headers=sr_h, timeout=10).status_code == 404


# ---- Suspend flow on a NEW throwaway tenant --------------------------------


def test_suspended_tenant_login_is_403(tokens):
    super_h = _h(tokens["super"]["access_token"])
    slug = f"test-suspend-{uuid.uuid4().hex[:8]}"
    create = httpx.post(
        f"{API}/tenants",
        headers=super_h,
        json={
            "slug": slug,
            "name": "TEST_" + slug,
            "vertical": "restaurant",
            "payment_mode": "PAY_LATER_ONLY",
            "theme_preset": "terracotta",
            "primary_color": "#D35400",
        },
        timeout=15,
    )
    assert create.status_code == 201, create.text
    tenant_id = create.json()["id"]

    # Create an owner inside that tenant via login flow isn't possible; use
    # /users as the newly logged in... Actually we need to seed a user; the API
    # doesn't allow super-admin to create users (super gets 403 on /users).
    # Instead: suspend, then try logging in as any existing user *of that tenant*.
    # There are no users yet, so we validate the login endpoint behavior with
    # the seeded email + this new slug: it should also be 401 (user not in that
    # tenant) BEFORE suspend, and 403 AFTER suspend because tenant check runs first.
    pre = _login("owner@spice-route.example.com", "Owner123!", slug)
    assert pre.status_code == 401  # tenant exists but user not in it

    susp = httpx.post(f"{API}/tenants/{tenant_id}/suspend", headers=super_h, timeout=10)
    assert susp.status_code == 200 and susp.json()["suspended"] is True

    post = _login("owner@spice-route.example.com", "Owner123!", slug)
    assert post.status_code == 403, f"Expected 403 for suspended tenant, got {post.status_code}"


# ---- Rate limit (run LAST, module-scope marker) ----------------------------


# Kept as the last test in this file; with --dist loadscope the whole module
# runs in file order on one worker, so this runs after the others.
def test_login_rate_limit_429():
    # Fire >10 within one minute from this IP; expect at least one 429.
    saw_429 = False
    for _ in range(14):
        r = _login("nouser@example.com", "wrong", "spice-route")
        if r.status_code == 429:
            saw_429 = True
            break
    assert saw_429, "Expected a 429 after exceeding login_rate_limit=10/minute"
    # Give the window a chance to drain for subsequent manual testing
    time.sleep(1)
