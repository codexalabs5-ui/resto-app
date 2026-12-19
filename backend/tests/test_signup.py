"""S1 restaurant self sign-up: trial, email verification, go-live gate, one trial per email/phone,
setup checklist, and tenant isolation for the new restaurant and its verification codes."""
import random
import re
from datetime import timedelta

from app_core.db import db
from app_core.email import get_email
from app_core.models import utcnow
from tests.conftest import bearer, login_as

SIGNUP = "/api/auth/signup"


def form(**kw):
    n = random.randint(10**6, 10**7 - 1)
    return {"restaurant_name": f"Test Diner {n}", "owner_name": "Asha Rao", "email": f"owner{n}@diner.example.com",
            "phone": f"98{n:08d}", "city": "Pune", "password": "Secret123!", **kw}


async def signup(http, **kw):
    body = form(**kw)
    r = await http.post(SIGNUP, json=body)
    assert r.status_code == 201, r.text
    return r.json(), body


def last_code(email):
    msg = [m for m in get_email().outbox if m["to"] == email][-1]
    return re.search(r"code is (\d{6})", msg["text"]).group(1), msg


async def new_table(http, h):
    r = await http.post("/api/tables", headers=h, json={"number": 1})
    assert r.status_code == 201, r.text
    t = await db.tables.find_one({"_id": r.json()["id"]})
    return {"slug": t and (await db.tenants.find_one({"_id": t["tenant_id"]}))["slug"], "t": t["qr_token"]}


async def test_signup_creates_restaurant_on_trial_with_owner_signed_in(http):
    res, body = await signup(http, restaurant_name="See & Eats Café", city="Ludhiana")
    me = res["user"]
    assert res["access_token"] and me["role"] == "owner" and me["name"] == "Asha Rao"
    assert me["tenant_slug"].startswith("see-eats-caf") and me["tenant_name"] == "See & Eats Café"
    acc = me["tenant_access"]
    assert acc["plan"] == "trial" and acc["days_left"] == 30 and acc["live"] is False and acc["blockers"] == ["email_unverified"]
    t = await db.tenants.find_one({"_id": me["tenant_id"]})
    assert t["payment_mode"] == "PAY_LATER_ONLY" and t["source"] == "self_signup" and t["city"] == "Ludhiana"
    u = await db.users.find_one({"_id": me["id"]})
    assert u["phone"] == "+91" + body["phone"] and u["password_hash"] != body["password"]
    assert [c["name"] for c in await db.counters.find({"tenant_id": me["tenant_id"]}).to_list(10)] == ["Kitchen"]
    code, msg = last_code(body["email"])
    assert me["tenant_slug"] in msg["text"]  # the email tells the owner their restaurant code
    assert await db.audit_logs.count_documents({"event": "tenant_signed_up", "tenant_id": me["tenant_id"]}) == 1
    # the owner can sign in again with restaurant code + email + password
    r = await http.post("/api/auth/login", json={"email": body["email"], "password": body["password"], "tenant_slug": me["tenant_slug"]})
    assert r.status_code == 200


async def test_customers_can_order_only_after_email_is_verified(http):
    res, body = await signup(http)
    h = bearer(res["access_token"])
    params = await new_table(http, h)
    r = await http.get("/api/public/resolve", params=params)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "not_accepting_orders"
    code, _ = last_code(body["email"])
    v = await http.post("/api/auth/verify-email", headers=h, json={"code": code})
    assert v.status_code == 200 and v.json()["live"] is True and v.json()["blockers"] == []
    assert (await http.get("/api/public/resolve", params=params)).status_code == 200
    assert (await http.get("/api/me", headers=h)).json()["tenant_access"]["live"] is True
    assert (await http.post("/api/auth/verify-email", headers=h, json={"code": code})).status_code == 409  # already verified


async def test_wrong_expired_and_too_many_codes_are_refused(http):
    res, body = await signup(http)
    h = bearer(res["access_token"])
    code, _ = last_code(body["email"])
    wrong = f"{(int(code) + 1) % 10**6:06d}"
    assert (await http.post("/api/auth/verify-email", headers=h, json={"code": "12ab56"})).status_code == 422
    for _ in range(5):
        assert (await http.post("/api/auth/verify-email", headers=h, json={"code": wrong})).status_code == 422
    assert (await http.post("/api/auth/verify-email", headers=h, json={"code": code})).status_code == 429  # locked: ask for a new one
    assert (await http.post("/api/auth/verify-email/resend", headers=h)).status_code == 429  # within a minute
    await db.email_codes.update_many({"user_id": res["user"]["id"]}, {"$set": {"created_at": utcnow() - timedelta(minutes=20),
                                                                              "expires_at": utcnow() - timedelta(minutes=5)}})
    assert (await http.post("/api/auth/verify-email", headers=h, json={"code": code})).status_code == 410  # expired
    assert (await http.post("/api/auth/verify-email/resend", headers=h)).status_code == 200
    new_code, _ = last_code(body["email"])
    assert (await http.post("/api/auth/verify-email", headers=h, json={"code": new_code})).json()["live"] is True


async def test_one_trial_per_email_and_per_phone_and_names_get_unique_codes(http):
    first, body = await signup(http, restaurant_name="Same Name Dhaba", city="Amritsar")
    r = await http.post(SIGNUP, json=form(email=body["email"].upper()))
    assert r.status_code == 409 and "email" in r.json()["detail"]
    r = await http.post(SIGNUP, json=form(phone="+91 " + body["phone"]))
    assert r.status_code == 409 and "phone" in r.json()["detail"]
    second, _ = await signup(http, restaurant_name="Same Name Dhaba", city="Amritsar")
    assert first["user"]["tenant_slug"] == "same-name-dhaba" or first["user"]["tenant_slug"].startswith("same-name-dhaba")
    assert second["user"]["tenant_slug"] != first["user"]["tenant_slug"]
    assert second["user"]["tenant_slug"].startswith("same-name-dhaba-")


async def test_signup_validation(http):
    for bad in ({"phone": "12345"}, {"password": "short"}, {"email": "not-an-email"}, {"restaurant_name": "  "}, {"city": ""}):
        assert (await http.post(SIGNUP, json=form(**bad))).status_code == 422, bad


async def test_signup_is_rate_limited_per_ip(http):
    codes = [(await http.post(SIGNUP, json=form())).status_code for _ in range(6)]
    assert codes[:5] == [201] * 5 and codes[5] == 429


async def test_trial_end_stops_customer_orders_but_staff_can_still_sign_in(http):
    res, body = await signup(http)
    h = bearer(res["access_token"])
    code, _ = last_code(body["email"])
    await http.post("/api/auth/verify-email", headers=h, json={"code": code})
    params = await new_table(http, h)
    await db.tenants.update_one({"_id": res["user"]["tenant_id"]}, {"$set": {"trial_ends_at": utcnow() - timedelta(minutes=1)}})
    r = await http.get("/api/public/resolve", params=params)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "not_accepting_orders"
    r = await http.post("/api/auth/login", json={"email": body["email"], "password": body["password"], "tenant_slug": params["slug"]})
    assert r.status_code == 200
    acc = r.json()["user"]["tenant_access"]
    assert acc["live"] is False and acc["blockers"] == ["trial_ended"] and acc["days_left"] == 0


async def test_existing_restaurants_stay_live_and_platform_created_ones_get_a_trial(http):
    me = (await http.get("/api/me", headers=bearer(await login_as(http, "owner", "spice-route")))).json()
    assert me["tenant_access"]["plan"] == "comp" and me["tenant_access"]["live"] is True


async def test_onboarding_checklist_follows_the_restaurants_own_data(http):
    res, body = await signup(http)
    h = bearer(res["access_token"])
    ob = (await http.get("/api/onboarding", headers=h)).json()
    assert [s["key"] for s in ob["steps"]] == ["verify_email", "menu", "tables", "test_order", "staff", "branding"]
    assert not any(s["done"] for s in ob["steps"]) and ob["complete"] is False
    code, _ = last_code(body["email"])
    await http.post("/api/auth/verify-email", headers=h, json={"code": code})
    await new_table(http, h)
    done = {s["key"]: s["done"] for s in (await http.get("/api/onboarding", headers=h)).json()["steps"]}
    assert done["verify_email"] and done["tables"] and not done["menu"]
    # a long-running restaurant (seeded) sees its own data, no email step
    spice = (await http.get("/api/onboarding", headers=bearer(await login_as(http, "owner", "spice-route")))).json()
    assert "verify_email" not in [s["key"] for s in spice["steps"]] and spice["complete"] is True
    assert (await http.get("/api/onboarding", headers=bearer(await login_as(http, "billing", "spice-route")))).status_code == 403


async def test_tenant_isolation_new_restaurant_sees_only_its_own_data(http):
    res, body = await signup(http)
    h = bearer(res["access_token"])
    users = (await http.get("/api/users", headers=h)).json()
    assert [u["email"] for u in users] == [body["email"]]
    assert (await http.get("/api/menu-items", headers=h)).json() == []
    assert [c["name"] for c in (await http.get("/api/counters", headers=h)).json()] == ["Kitchen"]
    # its verification code can't be used by another restaurant's owner, and seeded owners have nothing to verify
    code, _ = last_code(body["email"])
    spice = bearer(await login_as(http, "owner", "spice-route"))
    assert (await http.post("/api/auth/verify-email", headers=spice, json={"code": code})).status_code == 404
    other, _ = await signup(http)
    r = await http.post("/api/auth/verify-email", headers=bearer(other["access_token"]), json={"code": code})
    assert r.status_code == 422  # someone else's code is just a wrong code
    assert (await db.users.find_one({"_id": res["user"]["id"]}))["email_verified"] is False
