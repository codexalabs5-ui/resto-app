"""Live curl-style tests against the preview URL for cookie/CSRF/bearer flows.

Validates D-17 cookie behavior from the review request. Runs with:
   pytest tests/test_curl_cookie_flow.py -v --no-header
This file is NOT marked integration so it runs with default pytest.
Actually, since it hits the live preview URL and uses rate-limited login,
mark it integration too so the default suite stays offline.
"""
from __future__ import annotations

import os

import httpx
import pytest

BASE = os.environ.get("EXPO_PUBLIC_BACKEND_URL")
if not BASE:
    env_path = "/app/frontend/.env"
    if os.path.exists(env_path):
        for line in open(env_path):
            if line.startswith("EXPO_PUBLIC_BACKEND_URL="):
                BASE = line.split("=", 1)[1].strip().strip('"')
                break
BASE = (BASE or "").rstrip("/")
API = f"{BASE}/api"
LOCAL_API = "http://localhost:8001/api"

pytestmark = [pytest.mark.integration, pytest.mark.curl]


def _cookie_login(client: httpx.Client, email: str, password: str, slug: str | None):
    return client.post(
        f"{API}/auth/login",
        json={"email": email, "password": password, "tenant_slug": slug, "mode": "cookie"},
        timeout=20,
    )


def test_cookie_login_sets_httponly_cookie_on_preview_url():
    with httpx.Client() as c:
        r = _cookie_login(c, "admin@spice-route.example.com", "Admin123!", "spice-route")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["access_token"] is None, "access_token must be null in cookie mode"
        csrf = body["csrf_token"]
        assert csrf and body["token_type"] == "cookie"
        raw = r.headers["set-cookie"].lower()
        assert "re_session=" in raw
        assert "httponly" in raw
        assert "path=/api" in raw
        # Preview proxy rewrites SameSite=strict -> SameSite=None; Partitioned (D-17).
        # We only assert HttpOnly + Path on the public URL; strict is verified via localhost below.


def test_backend_sends_samesite_strict_on_localhost():
    # Via localhost (direct container), the backend's own Set-Cookie should be SameSite=strict.
    with httpx.Client() as c:
        r = c.post(
            f"{LOCAL_API}/auth/login",
            json={"email": "admin@spice-route.example.com", "password": "Admin123!",
                  "tenant_slug": "spice-route", "mode": "cookie"},
            timeout=10,
        )
        assert r.status_code == 200
        raw = r.headers["set-cookie"].lower()
        assert "samesite=strict" in raw, f"expected strict in {raw}"
        assert "secure" in raw
        assert "httponly" in raw


def test_cookie_write_requires_csrf_and_logout_revokes():
    with httpx.Client() as c:
        r = _cookie_login(c, "admin@spice-route.example.com", "Admin123!", "spice-route")
        assert r.status_code == 200, r.text
        csrf = r.json()["csrf_token"]
        cookie_hdr = {"Cookie": c.cookies.jar._cookies.__repr__()}  # noqa: SLF001  (unused, kept for debug)

        # POST without CSRF -> 403
        payload = {"email": f"TEST_curl_{os.urandom(4).hex()}@spice-route.example.com",
                   "password": "Password1!", "role": "counter_staff", "name": "T"}
        no_csrf = c.post(f"{API}/users", json=payload, timeout=15)
        assert no_csrf.status_code == 403, no_csrf.text

        # POST with CSRF -> 201
        ok = c.post(f"{API}/users", json=payload, headers={"X-CSRF-Token": csrf}, timeout=15)
        assert ok.status_code == 201, ok.text
        uid = ok.json()["id"]

        # Logout without CSRF -> 403
        out_no = c.post(f"{API}/auth/logout", timeout=10)
        assert out_no.status_code == 403

        # Logout with CSRF -> 200 and cookie Max-Age=0
        out = c.post(f"{API}/auth/logout", headers={"X-CSRF-Token": csrf}, timeout=10)
        assert out.status_code == 200
        set_cookie = out.headers["set-cookie"].lower()
        assert "re_session=" in set_cookie and "max-age=0" in set_cookie and "path=/api" in set_cookie

        # Replaying old cookie -> 401 (revoked server-side)
        # Grab the pre-logout cookie value from the login response headers
        login_set = r.headers["set-cookie"]
        token_val = login_set.split("re_session=", 1)[1].split(";", 1)[0]
        replay = httpx.get(f"{API}/me", headers={"Cookie": f"re_session={token_val}"}, timeout=10)
        assert replay.status_code == 401, replay.text

        # Cleanup: login again as bearer, delete the temp user
        tok = httpx.post(f"{API}/auth/login", json={
            "email": "admin@spice-route.example.com", "password": "Admin123!", "tenant_slug": "spice-route"
        }, timeout=15).json()["access_token"]
        httpx.delete(f"{API}/users/{uid}", headers={"Authorization": f"Bearer {tok}"}, timeout=10)


def test_bearer_logout_revokes_bearer_token():
    tok = httpx.post(f"{API}/auth/login", json={
        "email": "billing@spice-route.example.com", "password": "Billing123!", "tenant_slug": "spice-route"
    }, timeout=15).json()["access_token"]
    assert httpx.get(f"{API}/me", headers={"Authorization": f"Bearer {tok}"}, timeout=10).status_code == 200
    assert httpx.post(f"{API}/auth/logout", headers={"Authorization": f"Bearer {tok}"}, timeout=10).status_code == 200
    assert httpx.get(f"{API}/me", headers={"Authorization": f"Bearer {tok}"}, timeout=10).status_code == 401


def test_cross_channel_tokens_are_rejected():
    # Get a bearer token
    tok = httpx.post(f"{API}/auth/login", json={
        "email": "admin@spice-route.example.com", "password": "Admin123!", "tenant_slug": "spice-route"
    }, timeout=15).json()["access_token"]
    # Sending bearer token as cookie -> 401
    r = httpx.get(f"{API}/me", headers={"Cookie": f"re_session={tok}"}, timeout=10)
    assert r.status_code == 401, r.text
    # Get a cookie token
    with httpx.Client() as c:
        r2 = _cookie_login(c, "admin@spice-route.example.com", "Admin123!", "spice-route")
        set_cookie = r2.headers["set-cookie"]
        cookie_token = set_cookie.split("re_session=", 1)[1].split(";", 1)[0]
    # Sending cookie token as bearer -> 401
    r3 = httpx.get(f"{API}/me", headers={"Authorization": f"Bearer {cookie_token}"}, timeout=10)
    assert r3.status_code == 401


def test_forged_and_malformed_cookie_rejected():
    r = httpx.get(f"{API}/me", headers={"Cookie": "re_session=not-a-jwt"}, timeout=10)
    assert r.status_code == 401
    r2 = httpx.get(f"{API}/me", timeout=10)
    assert r2.status_code == 401


def test_cors_preflight_allowed_origin_vs_evil():
    good = BASE  # the preview URL is in CORS_ORIGINS
    pre_headers = {
        "Origin": good,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type,x-csrf-token",
    }
    r = httpx.options(f"{API}/auth/login", headers=pre_headers, timeout=10)
    assert r.status_code == 200
    assert r.headers.get("access-control-allow-origin") == good
    assert r.headers.get("access-control-allow-credentials") == "true"

    evil = {"Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type"}
    r2 = httpx.options(f"{API}/auth/login", headers=evil, timeout=10)
    # Starlette returns 400 for disallowed origin preflight
    assert "access-control-allow-origin" not in {k.lower() for k in r2.headers}
