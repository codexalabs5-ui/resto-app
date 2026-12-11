"""Milestone 2: money maths, menu (TC-MNU-*), tables/QR (TC-TBL-*), branding/uploads (TC-TEN-03/04),
staff management (USR-01/02), unique indexes, and tenant isolation for every new resource."""
import uuid
from io import BytesIO

import pytest
from PIL import Image
from pymongo.errors import DuplicateKeyError

from app_core.db import db
from app_core.money import format_inr, line_subtotal, line_tax, line_total
from tests.conftest import bearer, login, login_as


# ---------------- money (no floats, half-up to the paisa) ----------------
@pytest.mark.parametrize("price,qty,rate,tax", [
    (1000, 1, 5, 50), (1010, 1, 5, 51), (1009, 1, 5, 50), (999, 1, 18, 180),
    (28000, 3, 5, 4200), (11000, 2, 18, 3960), (1, 1, 5, 0), (10, 1, 5, 1), (0, 5, 18, 0),
])
def test_line_tax_rounds_half_up_to_paisa(price, qty, rate, tax):
    assert line_tax(price, qty, rate) == tax
    assert line_total(price, qty, rate) == price * qty + tax


def test_money_rejects_floats_bad_rates_and_negatives():
    for bad in (lambda: line_tax(100.0, 1, 5), lambda: line_subtotal(100, 1.5), lambda: line_tax(True + 0.5, 1, 5)):
        with pytest.raises(TypeError):
            bad()
    with pytest.raises(ValueError):
        line_tax(100, 1, 12)
    with pytest.raises(ValueError):
        line_subtotal(-1, 1)
    assert format_inr(123456) == "₹1,234.56" and format_inr(5) == "₹0.05"


# ---------------- helpers ----------------
def uniq(prefix="X"):
    return f"{prefix} {uuid.uuid4().hex[:6]}"


async def ids(slug, coll):
    t = await db.tenants.find_one({"slug": slug})
    return [d["_id"] async for d in db[coll].find({"tenant_id": t["_id"]}, {"_id": 1})]


async def new_counter_and_category(http, h):
    c = (await http.post("/api/counters", headers=h, json={"name": uniq("Counter")})).json()
    k = (await http.post("/api/categories", headers=h, json={"name": uniq("Cat")})).json()
    return c, k


def item_body(counter_id, category_id, **kw):
    return {"name": uniq("Dish"), "description": "Tasty", "category_id": category_id, "counter_id": counter_id,
            "price_paise": 28000, "tax_rate": 5, "is_veg": True, "available": True, **kw}


# ---------------- menu ----------------
async def test_tc_mnu_01_create_category_and_item_with_all_fields(http):
    h = bearer(await login_as(http, "admin", "spice-route"))
    c, k = await new_counter_and_category(http, h)
    r = await http.post("/api/menu-items", headers=h, json=item_body(c["id"], k["id"], tax_rate=18, is_veg=False, price_paise=11000))
    assert r.status_code == 201, r.text
    item = r.json()
    assert (item["price_paise"], item["tax_rate"], item["tax_paise"], item["price_with_tax_paise"]) == (11000, 18, 1980, 12980)
    assert item["is_veg"] is False and item["image_url"] is None  # TC-MNU-06: no image -> client shows fallback
    r = await http.patch(f"/api/menu-items/{item['id']}", headers=h, json={"available": False})
    assert r.json()["available"] is False


async def test_tc_mnu_02_invalid_items_rejected(http):
    h = bearer(await login_as(http, "admin", "spice-route"))
    c, k = await new_counter_and_category(http, h)
    good = item_body(c["id"], k["id"])
    bads = [
        {k2: v for k2, v in good.items() if k2 != "counter_id"},  # no counter
        {**good, "price_paise": -100}, {**good, "price_paise": 120.5}, {**good, "price_paise": "100"},
        {**good, "name": "   "}, {**good, "tax_rate": 12}, {**good, "counter_id": "nope"}, {**good, "category_id": "nope"},
    ]
    for b in bads:
        assert (await http.post("/api/menu-items", headers=h, json=b)).status_code == 422, b
    created = (await http.post("/api/menu-items", headers=h, json=good)).json()
    assert (await http.patch(f"/api/menu-items/{created['id']}", headers=h, json={"counter_id": None})).status_code == 422


async def test_tc_mnu_05_delete_counter_that_has_items(http):
    h = bearer(await login_as(http, "admin", "spice-route"))
    c, k = await new_counter_and_category(http, h)
    item = (await http.post("/api/menu-items", headers=h, json=item_body(c["id"], k["id"]))).json()
    assert (await http.delete(f"/api/counters/{c['id']}", headers=h)).status_code == 409
    assert (await http.delete(f"/api/categories/{k['id']}", headers=h)).status_code == 409
    assert (await http.delete(f"/api/menu-items/{item['id']}", headers=h)).status_code == 200
    assert (await http.delete(f"/api/counters/{c['id']}", headers=h)).status_code == 200


async def test_names_unique_per_tenant_case_insensitive(http):
    a = bearer(await login_as(http, "admin", "spice-route"))
    b = bearer(await login_as(http, "admin", "pasta-lane"))
    name = uniq("Grill")
    for path in ("/api/counters", "/api/categories"):
        assert (await http.post(path, headers=a, json={"name": name})).status_code == 201
        assert (await http.post(path, headers=a, json={"name": name.upper()})).status_code == 409
        assert (await http.post(path, headers=b, json={"name": name})).status_code == 201  # other tenant: allowed
    c, k = await new_counter_and_category(http, a)
    body = item_body(c["id"], k["id"])
    assert (await http.post("/api/menu-items", headers=a, json=body)).status_code == 201
    assert (await http.post("/api/menu-items", headers=a, json={**body, "name": body["name"].lower()})).status_code == 409
    t = await db.tenants.find_one({"slug": "spice-route"})
    with pytest.raises(DuplicateKeyError):  # the index itself, not just the route
        await db.counters.insert_one({"_id": uuid.uuid4().hex, "tenant_id": t["_id"], "name_lower": name.lower()})


async def test_unique_indexes_names_table_numbers_and_qr_tokens():
    """The DB itself rejects duplicates (not only the routes): per-tenant names, table numbers; global QR tokens."""
    a = (await db.tenants.find_one({"slug": "spice-route"}))["_id"]
    b = (await db.tenants.find_one({"slug": "pasta-lane"}))["_id"]
    for coll in ("counters", "categories", "menu_items"):
        name = uniq("idx").lower()
        await db[coll].insert_one({"_id": uuid.uuid4().hex, "tenant_id": a, "name_lower": name})
        with pytest.raises(DuplicateKeyError):
            await db[coll].insert_one({"_id": uuid.uuid4().hex, "tenant_id": a, "name_lower": name})
        await db[coll].insert_one({"_id": uuid.uuid4().hex, "tenant_id": b, "name_lower": name})  # other tenant: fine
        await db[coll].delete_many({"name_lower": name})
    token = uuid.uuid4().hex
    await db.tables.insert_one({"_id": uuid.uuid4().hex, "tenant_id": a, "number": 9001, "qr_token": token})
    with pytest.raises(DuplicateKeyError):  # same number, same tenant
        await db.tables.insert_one({"_id": uuid.uuid4().hex, "tenant_id": a, "number": 9001, "qr_token": uuid.uuid4().hex})
    with pytest.raises(DuplicateKeyError):  # same token, other tenant
        await db.tables.insert_one({"_id": uuid.uuid4().hex, "tenant_id": b, "number": 9001, "qr_token": token})
    await db.tables.insert_one({"_id": uuid.uuid4().hex, "tenant_id": b, "number": 9001, "qr_token": uuid.uuid4().hex})
    await db.tables.delete_many({"number": 9001})


# ---------------- tables & QR ----------------
async def test_tc_tbl_01_create_rename_deactivate_table(http):
    h = bearer(await login_as(http, "admin", "spice-route"))
    r = await http.post("/api/tables", headers=h, json={"number": 41})
    assert r.status_code == 201
    t = r.json()
    assert t["qr_url"].endswith(f"/r/spice-route?t={(await db.tables.find_one({'_id': t['id']}))['qr_token']}")
    assert (await http.post("/api/tables", headers=h, json={"number": 41})).status_code == 409
    r = await http.patch(f"/api/tables/{t['id']}", headers=h, json={"name": "Patio", "active": False})
    assert r.json()["name"] == "Patio" and r.json()["active"] is False
    token = (await db.tables.find_one({"_id": t["id"]}))["qr_token"]
    r = await http.get("/api/public/resolve", params={"slug": "spice-route", "t": token})
    assert r.status_code == 404 and r.json()["detail"]["code"] == "not_found"  # generic, see test_m3_m4


async def test_tc_tbl_02_tokens_unique_and_unguessable(http):
    tokens = [d["qr_token"] async for d in db.tables.find({}, {"qr_token": 1})]
    assert len(tokens) >= 16 and len(set(tokens)) == len(tokens)
    assert all(len(t) >= 24 for t in tokens)
    other = await db.tables.find_one({})
    with pytest.raises(DuplicateKeyError):
        await db.tables.insert_one({"_id": uuid.uuid4().hex, "tenant_id": "x", "number": 1, "qr_token": other["qr_token"]})


async def test_tc_tbl_03_05_06_07_resolve_rotate_tamper(http):
    h = bearer(await login_as(http, "admin", "spice-route"))
    a = await db.tenants.find_one({"slug": "spice-route"})
    t5 = await db.tables.find_one({"tenant_id": a["_id"], "number": 5})
    r = await http.get("/api/public/resolve", params={"slug": "spice-route", "t": t5["qr_token"]})
    assert r.status_code == 200 and r.json()["table"]["number"] == 5 and r.json()["restaurant"]["name"] == "Spice Route"

    old = t5["qr_token"]
    new = (await http.post(f"/api/tables/{t5['_id']}/rotate-token", headers=h)).json()["qr_url"].split("t=")[1]
    assert new != old
    r = await http.get("/api/public/resolve", params={"slug": "spice-route", "t": old})
    assert r.status_code == 404 and r.json()["detail"]["code"] == "not_found"
    assert (await http.get("/api/public/resolve", params={"slug": "spice-route", "t": new})).status_code == 200

    tampered = new[:-1] + ("A" if new[-1] != "A" else "B")
    assert (await http.get("/api/public/resolve", params={"slug": "spice-route", "t": tampered})).status_code == 404
    assert (await http.get("/api/public/resolve", params={"slug": "no-such-place", "t": new})).status_code == 404
    b = await db.tenants.find_one({"slug": "pasta-lane"})
    b_token = (await db.tables.find_one({"tenant_id": b["_id"]}))["qr_token"]
    r = await http.get("/api/public/resolve", params={"slug": "spice-route", "t": b_token})  # TC-TBL-07
    assert r.status_code == 404 and r.json()["detail"]["code"] == "not_found"


async def test_tc_tbl_04_qr_png_and_printable_pdf(http):
    h = bearer(await login_as(http, "billing", "spice-route"))
    tables = (await http.get("/api/tables", headers=h)).json()
    png = await http.get(f"/api/tables/{tables[0]['id']}/qr.png", headers=h)
    assert png.status_code == 200 and png.headers["content-type"] == "image/png"
    assert Image.open(BytesIO(png.content)).size[0] > 200
    pdf = await http.get("/api/tables/qr-sheet.pdf", headers=h)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and "attachment" in pdf.headers["content-disposition"]
    counter = bearer(await login_as(http, "counter1", "spice-route"))
    assert (await http.get("/api/tables/qr-sheet.pdf", headers=counter)).status_code == 403


# ---------------- uploads & branding ----------------
def png_bytes(fmt="PNG", size=(64, 64)):
    buf = BytesIO()
    Image.new("RGB", size, "#D35400").save(buf, format=fmt)
    return buf.getvalue()


async def test_tc_ten_03_logo_upload_types_and_size(http):
    h = bearer(await login_as(http, "owner", "spice-route"))
    for fmt, name in (("PNG", "logo.png"), ("JPEG", "logo.jpg")):
        r = await http.post("/api/uploads/images", headers=h, files={"file": (name, png_bytes(fmt), "image/png")})
        assert r.status_code == 201, r.text
        assert (await http.get(r.json()["url"])).status_code == 200
    r = await http.post("/api/uploads/images", headers=h, files={"file": ("evil.png", b"not an image at all", "image/png")})
    assert r.status_code == 415
    big = b"\x89PNG" + b"0" * (2 * 1024 * 1024 + 10)
    assert (await http.post("/api/uploads/images", headers=h, files={"file": ("big.png", big, "image/png")})).status_code == 413
    billing = bearer(await login_as(http, "billing", "spice-route"))
    assert (await http.post("/api/uploads/images", headers=billing, files={"file": ("l.png", png_bytes(), "image/png")})).status_code == 403
    assert (await http.get("/api/files/t/../../etc/passwd")).status_code == 404


async def test_tc_ten_04_preset_then_override_colour_and_font(http):
    h = bearer(await login_as(http, "owner", "pasta-lane"))
    key = (await http.post("/api/uploads/images", headers=h, files={"file": ("l.png", png_bytes(), "image/png")})).json()["key"]
    r = await http.put("/api/branding", headers=h, json={"theme_preset": "ocean", "font": "system", "logo_key": key})
    assert r.status_code == 200 and r.json()["primary_color"] == "#1F6F8B"
    r = await http.put("/api/branding", headers=h, json={"theme_preset": "ocean", "primary_color": "#123456", "font": "serif", "logo_key": key})
    assert r.json()["primary_color"] == "#123456" and r.json()["font"] == "serif"
    me = (await http.get("/api/me", headers=h)).json()
    assert (me["tenant_primary_color"], me["tenant_font"], me["tenant_logo_url"]) == ("#123456", "serif", f"/api/files/{key}")
    assert (await http.put("/api/branding", headers=h, json={"theme_preset": "ocean", "primary_color": "red"})).status_code == 422
    billing = bearer(await login_as(http, "billing", "pasta-lane"))
    assert (await http.put("/api/branding", headers=billing, json={"theme_preset": "forest"})).status_code == 403
    # Restore seed look for other tests/devs.
    await http.put("/api/branding", headers=h, json={"theme_preset": "forest", "font": "system", "logo_key": key})


# ---------------- staff management ----------------
async def test_usr_01_02_staff_add_edit_assign_deactivate(http):
    admin = bearer(await login_as(http, "admin", "spice-route"))
    counters = (await http.get("/api/counters", headers=admin)).json()
    email = f"{uniq('s').replace(' ', '')}@spice-route.example.com"
    r = await http.post("/api/users", headers=admin, json={"email": email, "password": "Password1!", "role": "counter_staff", "name": "New", "counter_ids": [counters[0]["id"]]})
    assert r.status_code == 201, r.text
    uid = r.json()["id"]
    r = await http.patch(f"/api/users/{uid}", headers=admin, json={"name": "Renamed", "counter_ids": [c["id"] for c in counters[:2]]})
    assert r.json()["name"] == "Renamed" and len(r.json()["counter_ids"]) == 2
    tok = await login(http, email, "Password1!", "spice-route")
    seen = (await http.get("/api/counters", headers=bearer(tok))).json()
    assert {c["id"] for c in seen} == {c["id"] for c in counters[:2]}
    assert (await http.patch(f"/api/users/{uid}", headers=admin, json={"disabled": True})).json()["disabled"] is True
    assert (await http.get("/api/me", headers=bearer(tok))).status_code == 401
    assert (await http.patch(f"/api/users/{uid}", headers=admin, json={"disabled": False})).json()["disabled"] is False
    owner_id = (await db.users.find_one({"email_lower": "owner@spice-route.example.com"}))["_id"]
    assert (await http.patch(f"/api/users/{owner_id}", headers=admin, json={"name": "Hijack"})).status_code == 403
    me_id = (await http.get("/api/me", headers=admin)).json()["id"]
    assert (await http.patch(f"/api/users/{me_id}", headers=admin, json={"role": "owner"})).status_code in (400, 403)


async def test_counter_staff_see_only_their_counters_and_items(http):
    tok = bearer(await login_as(http, "counter1", "spice-route"))
    me = (await http.get("/api/me", headers=tok)).json()
    counters = (await http.get("/api/counters", headers=tok)).json()
    assert [c["id"] for c in counters] == me["counter_ids"] and len(counters) == 1
    items = (await http.get("/api/menu-items", headers=tok)).json()
    assert items and all(i["counter_id"] in me["counter_ids"] for i in items)
    assert (await http.post("/api/counters", headers=tok, json={"name": "Nope"})).status_code == 403


# ---------------- tenant isolation for every new resource ----------------
async def test_tenant_a_cannot_read_or_write_tenant_b_menu_tables_branding(http):
    a = bearer(await login_as(http, "owner", "spice-route"))
    b_owner = bearer(await login_as(http, "owner", "pasta-lane"))
    for coll, path in (("counters", "counters"), ("categories", "categories"), ("menu_items", "menu-items"), ("tables", "tables")):
        b_ids = await ids("pasta-lane", coll)
        assert b_ids
        listed = {d["id"] for d in (await http.get(f"/api/{path}", headers=a)).json()}
        assert not listed & set(b_ids), coll
        for bid in b_ids[:3]:
            assert (await http.patch(f"/api/{path}/{bid}", headers=a, json={"name": "hacked"})).status_code in (404, 422), coll
            if coll != "tables":
                assert (await http.delete(f"/api/{path}/{bid}", headers=a)).status_code == 404, coll
    b_table = (await ids("pasta-lane", "tables"))[0]
    assert (await http.post(f"/api/tables/{b_table}/rotate-token", headers=a)).status_code == 404
    assert (await http.get(f"/api/tables/{b_table}/qr.png", headers=a)).status_code == 404
    assert await db.counters.count_documents({"name": "hacked"}) == 0

    # References to Tenant B objects are rejected on Tenant A writes.
    b_counter, b_cat = (await ids("pasta-lane", "counters"))[0], (await ids("pasta-lane", "categories"))[0]
    a_counter, a_cat = (await ids("spice-route", "counters"))[0], (await ids("spice-route", "categories"))[0]
    assert (await http.post("/api/menu-items", headers=a, json=item_body(b_counter, a_cat))).status_code == 422
    assert (await http.post("/api/menu-items", headers=a, json=item_body(a_counter, b_cat))).status_code == 422
    b_key = (await http.post("/api/uploads/images", headers=b_owner, files={"file": ("b.png", png_bytes(), "image/png")})).json()["key"]
    assert (await http.post("/api/menu-items", headers=a, json=item_body(a_counter, a_cat, image_key=b_key))).status_code == 422
    assert (await http.put("/api/branding", headers=a, json={"theme_preset": "forest", "logo_key": b_key})).status_code == 422
    email = f"{uniq('x').replace(' ', '')}@spice-route.example.com"
    r = await http.post("/api/users", headers=a, json={"email": email, "password": "Password1!", "role": "counter_staff", "name": "X", "counter_ids": [b_counter]})
    assert r.status_code == 422
    assert (await http.get("/api/branding", headers=a)).json()["slug"] == "spice-route"
