"""Platform administration: TEN-01, TEN-05, PLT-01. TC-TEN-01, TC-TEN-02, TC-TEN-05."""
from app_core.db import db
from app_core.models import Role
from app_core.seed import _upsert_user
from tests.conftest import bearer, login, login_as, login_super


async def test_tc_ten_01_and_02_create_tenant_unique_slug(http):
    sa = await login_super(http)
    r = await http.post("/api/tenants", headers=bearer(sa), json={"slug": "curry-house", "name": "Curry House", "payment_mode": "UPI_ONLY"})
    assert r.status_code == 201, r.text
    assert r.json()["slug"] == "curry-house"
    assert await db.tenants.count_documents({"slug": "curry-house", "vertical": "restaurant"}) == 1

    dup = await http.post("/api/tenants", headers=bearer(sa), json={"slug": "curry-house", "name": "Other"})
    assert dup.status_code == 409

    bad = await http.post("/api/tenants", headers=bearer(sa), json={"slug": "Bad Slug!", "name": "X"})
    assert bad.status_code == 422

    listed = (await http.get("/api/tenants", headers=bearer(sa))).json()
    assert {"spice-route", "pasta-lane", "curry-house"} <= {t["slug"] for t in listed}
    assert await db.audit_logs.count_documents({"event": "tenant_created"}) >= 1


async def test_tenant_owner_cannot_create_or_list_tenants(http):
    owner = await login_as(http, "owner", "spice-route")
    assert (await http.post("/api/tenants", headers=bearer(owner), json={"slug": "hack", "name": "Hack"})).status_code == 403
    assert (await http.get("/api/tenants", headers=bearer(owner))).status_code == 403


async def test_tc_ten_05_suspended_tenant_staff_cannot_log_in(http):
    """TC-TEN-05 (staff half; QR half arrives with the customer menu in Milestone 3)."""
    sa = await login_super(http)
    t = (await http.post("/api/tenants", headers=bearer(sa), json={"slug": "suspend-me", "name": "Suspend Me"})).json()
    await _upsert_user(tenant_id=t["id"], email="owner@suspend-me.example.com", password="Owner123!", role=Role.OWNER, name="O")
    live_token = await login(http, "owner@suspend-me.example.com", "Owner123!", "suspend-me")

    assert (await http.post(f"/api/tenants/{t['id']}/suspend", headers=bearer(sa))).json()["suspended"] is True
    r = await http.post("/api/auth/login", json={"email": "owner@suspend-me.example.com", "password": "Owner123!", "tenant_slug": "suspend-me"})
    assert r.status_code == 403
    assert (await http.get("/api/me", headers=bearer(live_token))).status_code == 403

    assert (await http.post(f"/api/tenants/{t['id']}/reactivate", headers=bearer(sa))).json()["suspended"] is False
    await login(http, "owner@suspend-me.example.com", "Owner123!", "suspend-me")
    assert await db.audit_logs.count_documents({"event": "tenant_suspended", "tenant_id": t["id"]}) == 1
