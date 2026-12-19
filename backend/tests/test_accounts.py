"""S2 accounts (USR-03/05): invite links for staff and admin-added owners, forgot / change password,
forced change of a temporary password, phone sign-in, and tenant isolation of every link."""
import random
import re
from datetime import timedelta

from app_core.db import db
from app_core.email import get_email
from app_core.models import utcnow
from tests.conftest import bearer, login_as, login_super

LOGIN = "/api/auth/login"


def token_of(url):
    return re.search(r"t=([\w-]+)", url).group(1)


def emailed_link(email):
    msg = [m for m in get_email().outbox if m["to"] == email][-1]
    return re.search(r"(http\S+set-password\?t=[\w-]+)", msg["text"]).group(1), msg


def phone():
    return f"9{random.randint(10**8, 10**9 - 1)}"


async def owner(http, slug="spice-route"):
    return bearer(await login_as(http, "owner", slug))


async def add_staff(http, h, **kw):
    n = random.randint(1, 10**9)
    body = {"email": f"staff{n}@spice-route.example.com", "role": "billing", "name": "Ravi Kumar", **kw}
    r = await http.post("/api/users", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json(), body


async def set_pw(http, url, password="NewSecret1!"):
    return await http.post("/api/auth/set-password", json={"token": token_of(url), "password": password})


async def test_invited_staff_sets_own_password_from_a_one_time_link(http):
    h = await owner(http)
    u, body = await add_staff(http, h)
    assert u["invite_pending"] and u["link"]["purpose"] == "invite" and "/set-password?t=" in u["link"]["url"]
    assert u["link"]["emailed"] and emailed_link(body["email"])[0] == u["link"]["url"]
    assert (await http.post(LOGIN, json={"email": body["email"], "password": "anything1", "tenant_slug": "spice-route"})).status_code == 401
    info = await http.get("/api/auth/password-link", params={"t": token_of(u["link"]["url"])})
    assert info.json() == {"purpose": "invite", "name": "Ravi Kumar", "email": body["email"],
                           "restaurant_name": "Spice Route", "restaurant_code": "spice-route"}
    r = await set_pw(http, u["link"]["url"])
    assert r.status_code == 200 and r.json()["user"]["email"] == body["email"]
    assert (await http.get("/api/me", headers=bearer(r.json()["access_token"]))).status_code == 200  # signed in straight away
    assert (await set_pw(http, u["link"]["url"], "Another1!")).status_code == 410  # works once
    assert (await http.post(LOGIN, json={"email": body["email"], "password": "NewSecret1!", "tenant_slug": "spice-route"})).status_code == 200
    users = (await http.get("/api/users", headers=h)).json()
    assert not next(x for x in users if x["id"] == u["id"])["invite_pending"]
    assert await db.audit_logs.count_documents({"event": "invite_accepted", "actor_id": u["id"]}) == 1
    assert await db.user_tokens.count_documents({"token_hash": token_of(u["link"]["url"])}) == 0  # only the hash is stored


async def test_bad_expired_and_replaced_links_are_refused(http):
    h = await owner(http)
    u, _ = await add_staff(http, h)
    assert (await http.get("/api/auth/password-link", params={"t": "x" * 40})).status_code == 404
    again = await http.post(f"/api/users/{u['id']}/access-link", headers=h)
    assert again.status_code == 200 and again.json()["purpose"] == "invite"
    assert (await set_pw(http, u["link"]["url"])).status_code == 404  # the new link replaced the old one
    await db.user_tokens.update_many({"user_id": u["id"]}, {"$set": {"expires_at": utcnow() - timedelta(minutes=1)}})
    assert (await set_pw(http, again.json()["url"])).status_code == 410
    fresh = (await http.post(f"/api/users/{u['id']}/access-link", headers=h)).json()
    await http.patch(f"/api/users/{u['id']}", headers=h, json={"disabled": True})
    assert (await set_pw(http, fresh["url"])).status_code == 410  # deactivated
    assert (await http.post(f"/api/users/{u['id']}/access-link", headers=h)).status_code == 409
    r = await http.post("/api/auth/set-password", json={"token": token_of(fresh["url"]), "password": "short"})
    assert r.status_code == 422


async def test_temporary_password_must_be_changed_and_change_signs_out_old_sessions(http):
    h = await owner(http)
    u, body = await add_staff(http, h, password="Temp1234!")
    assert not u["invite_pending"] and u["link"] is None
    r = await http.post(LOGIN, json={"email": body["email"], "password": "Temp1234!", "tenant_slug": "spice-route"})
    old = bearer(r.json()["access_token"])
    assert r.json()["user"]["must_change_password"] is True
    url = "/api/auth/change-password"
    assert (await http.post(url, headers=old, json={"current_password": "wrong", "new_password": "Better123!"})).status_code == 422
    assert (await http.post(url, headers=old, json={"current_password": "Temp1234!", "new_password": "Temp1234!"})).status_code == 422
    r = await http.post(url, headers=old, json={"current_password": "Temp1234!", "new_password": "Better123!"})
    assert r.status_code == 200 and r.json()["user"]["must_change_password"] is False
    new = bearer(r.json()["access_token"])
    assert (await http.get("/api/me", headers=new)).status_code == 200
    gone = await http.get("/api/me", headers=old)
    assert gone.status_code == 401 and "password was changed" in gone.json()["detail"]
    assert (await http.post(LOGIN, json={"email": body["email"], "password": "Better123!", "tenant_slug": "spice-route"})).status_code == 200


async def test_forgot_password_emails_a_reset_link_and_never_reveals_accounts(http):
    h = await owner(http)
    _, body = await add_staff(http, h, password="Temp1234!")
    session = bearer((await http.post(LOGIN, json={"email": body["email"], "password": "Temp1234!", "tenant_slug": "spice-route"})).json()["access_token"])
    before = len(get_email().outbox)
    answers = [(await http.post("/api/auth/forgot-password", json=j)).json() for j in (
        {"email": "nobody@spice-route.example.com", "tenant_slug": "spice-route"},
        {"email": body["email"], "tenant_slug": "no-such-place"},
        {"email": body["email"], "tenant_slug": "spice-route"})]
    assert answers[0] == answers[1] == answers[2]  # same answer whether or not the account exists
    assert len(get_email().outbox) == before + 1
    url, msg = emailed_link(body["email"])
    assert msg["subject"] == "Reset your password" and "1 hour" in msg["text"] and "spice-route" in msg["text"]
    assert (await http.get("/api/auth/password-link", params={"t": token_of(url)})).json()["purpose"] == "reset"
    assert (await set_pw(http, url, "Reset1234!")).status_code == 200
    assert (await http.get("/api/me", headers=session)).status_code == 401  # older sessions are signed out
    assert (await http.post(LOGIN, json={"email": body["email"], "password": "Reset1234!", "tenant_slug": "spice-route"})).status_code == 200
    # the platform admin can reset too (no restaurant code)
    await http.post("/api/auth/forgot-password", json={"email": "superadmin@platform.example.com"})
    assert "Reset your password" == emailed_link("superadmin@platform.example.com")[1]["subject"]


async def test_staff_sign_in_with_mobile_number(http):
    h = await owner(http)
    ph = phone()
    _, body = await add_staff(http, h, password="Temp1234!", phone=f"+91 {ph[:5]} {ph[5:]}")
    for typed in (ph, f"0{ph}", f"+91-{ph}"):
        r = await http.post(LOGIN, json={"phone": typed, "password": "Temp1234!", "tenant_slug": "spice-route"})
        assert r.status_code == 200 and r.json()["user"]["phone"] == f"+91{ph}", typed
    assert (await http.post(LOGIN, json={"phone": ph, "password": "wrong", "tenant_slug": "spice-route"})).status_code == 401
    assert (await http.post(LOGIN, json={"phone": ph, "password": "Temp1234!", "tenant_slug": "pasta-lane"})).status_code == 401
    assert (await http.post(LOGIN, json={"password": "Temp1234!", "tenant_slug": "spice-route"})).status_code == 422
    r = await http.post("/api/users", headers=h, json={"email": "dup@x.example.com", "role": "billing", "name": "Dup", "phone": ph})
    assert r.status_code == 409 and "mobile" in r.json()["detail"]
    other = await owner(http, "pasta-lane")  # the same number can work at another restaurant
    assert (await http.post("/api/users", headers=other, json={"email": "p@x.example.com", "role": "billing", "name": "P", "phone": ph})).status_code == 201
    assert (await http.post("/api/users", headers=h, json={"email": "bad@x.example.com", "role": "billing", "name": "B", "phone": "12345"})).status_code == 422


async def test_platform_admin_adds_a_restaurant_and_its_owner_sets_a_password(http):
    sa = bearer(await login_super(http))
    n = random.randint(1, 10**9)
    email = f"owner{n}@newplace.example.com"
    r = await http.post("/api/platform/tenants", headers=sa, json={"name": f"New Place {n}", "city": "Jalandhar",
                                                                   "owner_name": "Gurpreet", "owner_email": email, "owner_phone": phone()})
    assert r.status_code == 201, r.text
    d, link = r.json()["detail"], r.json()["link"]
    t = d["tenant"]
    assert t["slug"] == f"new-place-{n}" and t["access"]["plan"] == "trial" and t["access"]["live"] is True  # no email gate
    assert t["payment_mode"] == "PAY_LATER_ONLY" and d["users"][0]["invite_pending"] and d["counts"]["counters"] == 1
    assert link["purpose"] == "invite" and emailed_link(email)[0] == link["url"]
    s = await set_pw(http, link["url"], "Owner999!")
    assert s.status_code == 200 and s.json()["user"]["role"] == "owner" and s.json()["user"]["tenant_slug"] == t["slug"]
    # support: a reset link for the owner, later
    rl = await http.post(f"/api/platform/tenants/{t['id']}/users/{d['users'][0]['id']}/access-link", headers=sa)
    assert rl.status_code == 200 and rl.json()["purpose"] == "reset"
    events = [h["event"] for h in (await http.get(f"/api/platform/tenants/{t['id']}", headers=sa)).json()["history"]]
    assert {"tenant_created", "invite_accepted", "access_link_created"} <= set(events)
    own = await owner(http)
    assert (await http.post("/api/platform/tenants", headers=own, json={"name": "Hack", "city": "X", "owner_name": "X",
                                                                        "owner_email": "x@x.example.com"})).status_code == 403


async def test_links_respect_roles_and_tenants(http):
    h = await owner(http)
    spice_owner_id = next(u["id"] for u in (await http.get("/api/users", headers=h)).json() if u["role"] == "owner")
    admin = bearer(await login_as(http, "admin", "spice-route"))
    assert (await http.post(f"/api/users/{spice_owner_id}/access-link", headers=admin)).status_code == 403  # admin can't reset an owner
    pasta = await owner(http, "pasta-lane")
    assert (await http.post(f"/api/users/{spice_owner_id}/access-link", headers=pasta)).status_code == 404  # other restaurant
    billing = bearer(await login_as(http, "billing", "spice-route"))
    assert (await http.post(f"/api/users/{spice_owner_id}/access-link", headers=billing)).status_code == 403
    sa = bearer(await login_super(http))
    pasta_id = (await db.tenants.find_one({"slug": "pasta-lane"}))["_id"]
    r = await http.post(f"/api/platform/tenants/{pasta_id}/users/{spice_owner_id}/access-link", headers=sa)
    assert r.status_code == 404  # the user must belong to that restaurant
