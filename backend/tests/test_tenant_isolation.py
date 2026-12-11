"""Tenant isolation: USR-04, NFR-01. Proves a Tenant A user cannot read or write Tenant B data.

TC-USR-05, TC-NFR-01, TC-NFR-02.
"""
import ast
from pathlib import Path

import pytest
from fastapi import HTTPException
import jwt

from app_core.config import settings
from app_core.db import db
from app_core.models import Principal, Role
from app_core.repository import TenantRepo
from tests.conftest import bearer, login, login_as, login_super


async def _user_ids(slug: str) -> list[str]:
    t = await db.tenants.find_one({"slug": slug})
    return [u["_id"] async for u in db.users.find({"tenant_id": t["_id"]}, {"_id": 1})]


async def test_tc_usr_05_tenant_a_admin_requests_tenant_b_ids(http):
    """TC-USR-05 / TC-NFR-01: every user endpoint, called by Tenant A with Tenant B IDs, returns 404 and changes nothing."""
    owner_a = await login_as(http, "owner", "spice-route")
    b_ids = await _user_ids("pasta-lane")
    assert b_ids

    for uid in b_ids:
        assert (await http.get(f"/api/users/{uid}", headers=bearer(owner_a))).status_code == 404
        assert (await http.post(f"/api/users/{uid}/deactivate", headers=bearer(owner_a))).status_code == 404
        assert (await http.delete(f"/api/users/{uid}", headers=bearer(owner_a))).status_code == 404

    # Writes did not happen.
    assert sorted(await _user_ids("pasta-lane")) == sorted(b_ids)
    assert await db.users.count_documents({"_id": {"$in": b_ids}, "disabled": True}) == 0

    # List only returns own-tenant users.
    listed = (await http.get("/api/users", headers=bearer(owner_a))).json()
    assert listed and all(u["tenant_id"] == listed[0]["tenant_id"] for u in listed)
    assert not set(u["id"] for u in listed) & set(b_ids)


async def test_new_user_is_always_created_in_callers_tenant(http):
    """A write can't be aimed at another tenant: tenant_id comes from the principal, never the body."""
    owner_a = await login_as(http, "owner", "spice-route")
    b = await db.tenants.find_one({"slug": "pasta-lane"})
    r = await http.post(
        "/api/users",
        headers=bearer(owner_a),
        json={"email": "sneaky@x.com", "password": "Password1!", "role": "admin", "name": "S", "tenant_id": b["_id"]},
    )
    assert r.status_code == 201
    assert r.json()["tenant_id"] != b["_id"]


async def test_credentials_of_tenant_a_do_not_log_in_to_tenant_b(http):
    r = await http.post("/api/auth/login", json={"email": "owner@spice-route.example.com", "password": "Owner123!", "tenant_slug": "pasta-lane"})
    assert r.status_code == 401


async def test_forged_tenant_claim_in_token_is_ignored(http):
    """Even a validly-signed token claiming Tenant B is scoped by the user's DB record (Tenant A)."""
    token = await login_as(http, "owner", "spice-route")
    b = await db.tenants.find_one({"slug": "pasta-lane"})
    claims = dict(jwt.decode(token, options={"verify_signature": False}), tenant_id=b["_id"])
    forged = jwt.encode(claims, settings.jwt_secret, algorithm="HS256")
    listed = (await http.get("/api/users", headers=bearer(forged))).json()
    assert all(u["tenant_id"] != b["_id"] for u in listed)


async def test_tc_nfr_02_query_without_tenant_context_is_refused(http):
    """TC-NFR-02: the data-access layer refuses to run without a tenant context."""
    with pytest.raises(HTTPException) as e:
        TenantRepo(Principal(user_id="x", tenant_id=None, role=Role.OWNER, email="x@y.com"))
    assert e.value.status_code == 403

    # Platform admin has no tenant context, so tenant data APIs are refused.
    sa = await login_super(http)
    assert (await http.get("/api/users", headers=bearer(sa))).status_code == 403


def test_routes_never_touch_db_directly():
    """Structural guard for NFR-01: tenant routes must go through repository.py, never `db.<collection>`.

    routes_auth.py is the only exception (identity lookup by email/slug before a tenant is known).
    """
    allowed = {"routes_auth.py"}
    for path in Path(__file__).resolve().parent.parent.joinpath("app_core").glob("routes_*.py"):
        if path.name in allowed:
            continue
        tree = ast.parse(path.read_text())
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
        assert "db" not in imported, f"{path.name} imports db directly; use TenantRepo/PlatformRepo"


async def test_same_email_logins_are_scoped_by_tenant(http):
    """Login resolves the user strictly inside the given tenant."""
    tok = await login(http, "owner@pasta-lane.example.com", "Owner123!", "pasta-lane")
    assert (await http.get("/api/me", headers=bearer(tok))).json()["tenant_slug"] == "pasta-lane"
