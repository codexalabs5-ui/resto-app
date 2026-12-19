"""S3a: price plans and per-restaurant charges set by the platform admin (fixed monthly plans), plan limits,
free access / paid-until, the owner's own view, audit history, and tenant isolation."""
import random
from datetime import timedelta

from app_core.db import db
from app_core.models import utcnow
from tests.conftest import bearer, login_as, login_super
from tests.test_signup import last_code, new_table, signup


async def sa(http):
    return bearer(await login_super(http))


async def make_plan(http, h, **kw):
    body = {"name": f"Basic {random.randint(1, 10**9)}", "monthly_paise": 99900, **kw}
    r = await http.post("/api/plans", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def verified_restaurant(http):
    res, body = await signup(http)
    h = bearer(res["access_token"])
    code, _ = last_code(body["email"])
    await http.post("/api/auth/verify-email", headers=h, json={"code": code})
    return res["user"]["tenant_id"], h, res["user"]["tenant_slug"]


def billing(http, h, tid, **kw):
    return http.put(f"/api/platform/tenants/{tid}/billing", headers=h, json={"reason": "Agreed on call", **kw})


async def test_plans_are_created_listed_changed_and_archived_by_the_platform_admin_only(http):
    h = await sa(http)
    p = await make_plan(http, h, yearly_paise=999000, limits={"tables": 15, "staff": 5}, description="Small cafes")
    assert p["active"] and p["limits"] == {"tables": 15, "staff": 5, "counters": None}
    assert (await http.post("/api/plans", headers=h, json={"name": p["name"].upper(), "monthly_paise": 1})).status_code == 409
    r = await http.patch(f"/api/plans/{p['id']}", headers=h, json={"monthly_paise": 129900})
    assert r.status_code == 200 and r.json()["monthly_paise"] == 129900
    assert await db.audit_logs.count_documents({"event": "plan_changed", "meta.plan_id": p["id"]}) == 1
    assert (await http.patch(f"/api/plans/{p['id']}", headers=h, json={"active": False})).json()["active"] is False
    assert p["id"] in [x["id"] for x in (await http.get("/api/plans", headers=h)).json()]
    owner = bearer(await login_as(http, "owner", "spice-route"))
    assert (await http.get("/api/plans", headers=owner)).status_code == 403
    assert (await http.post("/api/plans", headers=owner, json={"name": "Hack", "monthly_paise": 0})).status_code == 403
    assert (await http.post("/api/plans", headers=h, json={"name": "Neg", "monthly_paise": -1})).status_code == 422


async def test_monthly_charge_adds_plan_custom_price_discount_and_extra_charges(http):
    h = await sa(http)
    tid, _, _ = await verified_restaurant(http)
    plan = await make_plan(http, h, monthly_paise=99900)
    d = (await billing(http, h, tid, plan_id=plan["id"])).json()["charges"]
    assert d["monthly_total_paise"] == 99900 and d["lines"] == [{"label": plan["name"], "amount_paise": 99900}]
    d = (await billing(http, h, tid, price_override_paise=79900, discount={"kind": "percent", "value": 15, "label": "Launch offer"})).json()["charges"]
    assert d["lines"][0] == {"label": f"{plan['name']} (custom price)", "amount_paise": 79900}
    assert d["lines"][1] == {"label": "Launch offer", "amount_paise": -11985}  # 15% of 799.00 = 119.85
    r = await http.post(f"/api/platform/tenants/{tid}/charges", headers=h,
                        json={"name": "Extra outlet", "amount_paise": 30000, "kind": "monthly", "reason": "Second branch"})
    assert r.status_code == 201
    r = await http.post(f"/api/platform/tenants/{tid}/charges", headers=h,
                        json={"name": "Setup and menu entry", "amount_paise": 150000, "kind": "one_time", "reason": "Onboarding"})
    d = r.json()["charges"]
    assert d["monthly_total_paise"] == 79900 - 11985 + 30000 and d["one_time_total_paise"] == 150000
    # a rupee discount bigger than the price never makes it negative; clearing fields goes back to the plan price
    d = (await billing(http, h, tid, discount={"kind": "amount", "value": 500000})).json()["charges"]
    assert d["monthly_total_paise"] == 30000
    d = (await billing(http, h, tid, discount=None, price_override_paise=None)).json()["charges"]
    assert d["monthly_total_paise"] == 99900 + 30000
    setup = next(c for c in d["extra_charges"] if c["kind"] == "one_time")
    r = await http.delete(f"/api/platform/tenants/{tid}/charges/{setup['id']}", headers=h, params={"reason": "Waived"})
    assert r.status_code == 200 and r.json()["charges"]["one_time_total_paise"] == 0
    assert (await http.delete(f"/api/platform/tenants/{tid}/charges/{setup['id']}", headers=h, params={"reason": "Again"})).status_code == 404


async def test_discount_with_an_end_date_stops_applying(http):
    h = await sa(http)
    tid, _, _ = await verified_restaurant(http)
    plan = await make_plan(http, h, monthly_paise=100000)
    until = (utcnow() + timedelta(days=90)).isoformat()
    d = (await billing(http, h, tid, plan_id=plan["id"], discount={"kind": "percent", "value": 50, "until": until})).json()["charges"]
    assert d["discount_active"] and d["monthly_total_paise"] == 50000
    await db.tenants.update_one({"_id": tid}, {"$set": {"discount.until": utcnow() - timedelta(days=1)}})
    d = (await http.get(f"/api/platform/tenants/{tid}", headers=h)).json()["charges"]
    assert not d["discount_active"] and d["monthly_total_paise"] == 100000


async def test_free_access_paid_until_and_trial_extension_control_go_live(http):
    h = await sa(http)
    tid, owner, slug = await verified_restaurant(http)
    params = await new_table(http, owner)
    plan = await make_plan(http, h)
    await billing(http, h, tid, plan_id=plan["id"])
    await db.tenants.update_one({"_id": tid}, {"$set": {"trial_ends_at": utcnow() - timedelta(minutes=1)}})
    assert (await http.get("/api/public/resolve", params=params)).status_code == 403  # trial over
    future = (utcnow() + timedelta(days=30)).isoformat()
    d = (await billing(http, h, tid, access={"plan": "paid", "until": future})).json()
    assert d["tenant"]["access"]["live"] and d["tenant"]["access"]["plan"] == "paid" and d["charges"]["monthly_total_paise"] == 99900
    assert (await http.get("/api/public/resolve", params=params)).status_code == 200
    d = (await billing(http, h, tid, access={"plan": "comp"})).json()  # free for good
    assert d["charges"]["free"] and d["charges"]["monthly_total_paise"] == 0 and d["tenant"]["access"]["days_left"] is None
    d = (await billing(http, h, tid, access={"plan": "comp", "until": future})).json()  # free for a month
    assert d["tenant"]["access"]["days_left"] == 30
    await db.tenants.update_one({"_id": tid}, {"$set": {"comp_until": utcnow() - timedelta(minutes=1),
                                                         "paid_until": utcnow() - timedelta(minutes=1)}})
    a = (await http.get("/api/me", headers=owner)).json()["tenant_access"]
    assert a["live"] is False and a["blockers"] == ["free_access_ended"]
    d = (await billing(http, h, tid, access={"plan": "trial", "until": future})).json()
    assert d["tenant"]["access"]["live"] and d["tenant"]["access"]["plan"] == "trial"
    # an end date in the past, or none for paid / trial, is refused
    past = (utcnow() - timedelta(days=1)).isoformat()
    assert (await billing(http, h, tid, access={"plan": "paid", "until": past})).status_code == 422
    assert (await billing(http, h, tid, access={"plan": "trial"})).status_code == 422


async def test_every_billing_change_needs_a_reason_and_is_in_the_history(http):
    h = await sa(http)
    tid, _, _ = await verified_restaurant(http)
    url = f"/api/platform/tenants/{tid}/billing"
    assert (await http.put(url, headers=h, json={"price_override_paise": 100})).status_code == 422  # no reason
    assert (await http.put(url, headers=h, json={"reason": "Nothing"})).status_code == 422  # nothing to change
    assert (await billing(http, h, tid, plan_id="no-such-plan")).status_code == 404
    old = await make_plan(http, h)
    await http.patch(f"/api/plans/{old['id']}", headers=h, json={"active": False})
    assert (await billing(http, h, tid, plan_id=old["id"])).status_code == 409  # no longer offered
    assert (await billing(http, h, tid, price_override_paise=49900, note="Pays by UPI on the 5th")).status_code == 200
    d = (await http.get(f"/api/platform/tenants/{tid}", headers=h)).json()
    change = next(x for x in d["history"] if x["event"] == "billing_changed")
    assert change["meta"]["reason"] == "Agreed on call" and change["meta"]["after"]["price_override_paise"] == 49900
    assert change["by"] == "superadmin@platform.example.com" and d["charges"]["note"] == "Pays by UPI on the 5th"
    assert [x["event"] for x in d["history"]][-1] == "tenant_signed_up"


async def test_plan_limits_stop_extra_tables_staff_and_counters(http):
    h = await sa(http)
    tid, owner, _ = await verified_restaurant(http)
    plan = await make_plan(http, h, limits={"tables": 1, "staff": 2, "counters": 1})
    await billing(http, h, tid, plan_id=plan["id"])
    assert (await http.post("/api/tables", headers=owner, json={"number": 1})).status_code == 201
    r = await http.post("/api/tables", headers=owner, json={"number": 2})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "plan_limit" and "up to 1 tables" in r.json()["detail"]["message"]
    staff = {"email": "cook@diner.example.com", "password": "Secret123!", "role": "billing", "name": "Cook"}
    assert (await http.post("/api/users", headers=owner, json=staff)).status_code == 201
    assert (await http.post("/api/users", headers=owner, json={**staff, "email": "two@diner.example.com"})).status_code == 403
    assert (await http.post("/api/counters", headers=owner, json={"name": "Bar", "active": True})).status_code == 403  # Kitchen exists
    await http.patch(f"/api/plans/{plan['id']}", headers=h, json={"limits": {"tables": 5}})  # upgrade the plan
    assert (await http.post("/api/tables", headers=owner, json={"number": 2})).status_code == 201
    assert (await http.post("/api/counters", headers=owner, json={"name": "Bar", "active": True})).status_code == 201


async def test_owner_sees_own_subscription_and_cannot_use_the_console(http):
    h = await sa(http)
    tid, owner, _ = await verified_restaurant(http)
    plan = await make_plan(http, h, monthly_paise=149900, limits={"tables": 20})
    await billing(http, h, tid, plan_id=plan["id"], discount={"kind": "amount", "value": 50000, "label": "Pilot offer"})
    s = (await http.get("/api/subscription", headers=owner)).json()
    assert s["charges"]["monthly_total_paise"] == 99900 and s["charges"]["plan"]["limits"]["tables"] == 20
    assert s["usage"] == {"tables": 0, "staff": 1, "counters": 1} and s["access"]["plan"] == "trial"
    # Spice Route sees only its own (no plan assigned: nothing to pay)
    spice = (await http.get("/api/subscription", headers=bearer(await login_as(http, "owner", "spice-route")))).json()
    assert spice["charges"]["plan"] is None and spice["charges"]["monthly_total_paise"] == 0
    assert (await http.get("/api/subscription", headers=bearer(await login_as(http, "billing", "spice-route")))).status_code == 403
    for method, url, body in (("get", f"/api/platform/tenants/{tid}", None), ("get", "/api/platform/tenants", None),
                              ("put", f"/api/platform/tenants/{tid}/billing", {"reason": "x" * 5, "access": {"plan": "comp"}}),
                              ("post", f"/api/platform/tenants/{tid}/charges", {"name": "x" * 3, "amount_paise": 1, "kind": "monthly", "reason": "xxx"})):
        r = await http.request(method.upper(), url, headers=owner, json=body)
        assert r.status_code == 403, url
    assert (await db.tenants.find_one({"_id": tid})).get("plan") == "trial"  # unchanged


async def test_console_lists_filters_and_edits_restaurants(http):
    h = await sa(http)
    tid, _, slug = await verified_restaurant(http)
    rows = (await http.get("/api/platform/tenants", headers=h, params={"status": "trial"})).json()
    row = next(r for r in rows if r["id"] == tid)
    assert row["owner_name"] == "Asha Rao" and row["city"] == "Pune" and row["access"]["plan"] == "trial"
    assert all(r["access"]["plan"] == "trial" for r in rows)
    assert [r["slug"] for r in (await http.get("/api/platform/tenants", headers=h, params={"q": slug})).json()] == [slug]
    comp = (await http.get("/api/platform/tenants", headers=h, params={"status": "comp"})).json()
    assert {"spice-route", "pasta-lane"} <= {r["slug"] for r in comp}
    r = await http.patch(f"/api/platform/tenants/{tid}", headers=h, json={"name": "See and Eats", "payment_mode": "BOTH", "reason": "Owner asked"})
    d = r.json()
    assert r.status_code == 200 and d["tenant"]["name"] == "See and Eats" and d["tenant"]["slug"] == slug
    assert d["tenant"]["payment_mode"] == "BOTH" and d["counts"]["staff"] == 1 and d["users"][0]["role"] == "owner"
    assert (await http.patch(f"/api/platform/tenants/{tid}", headers=h, json={"name": "No reason"})).status_code == 422
    assert (await http.get("/api/platform/tenants/nope", headers=h)).status_code == 404
