"""Theme foundation: versioned definitions, one resolver (menu, dashboards, PDF), premium entitlements."""
import re

import pytest
from pydantic import ValidationError
from reportlab.lib.colors import HexColor

from app_core.db import db
from app_core.themes import BUILTIN, ThemeDefinition
from tests.conftest import bearer, login_as
from tests.test_billing import complete, sample_table
from tests.test_presence_groups import fresh_table, staff


async def brand(http, slug, theme, **kw):
    h = bearer(await login_as(http, "owner", slug))
    return await http.put("/api/branding", headers=h, json={"theme_preset": theme, "font": "system", **kw})


def good(**over):
    d = BUILTIN[0].model_dump()
    d.update(over)
    return d


async def test_presets_migrated_to_versioned_definitions(http):
    for t in ("terracotta", "forest", "ocean", "berry", "charcoal", "saffron-gold"):
        d = await db.themes.find_one({"_id": t})
        assert d["schema_version"] == 1 and d["type"] in ("BASIC", "LAYOUT") and d["tokens"]["colors"]["primary"].startswith("#")
    assert (await db.themes.find_one({"_id": "saffron-gold"}))["is_premium"] is True
    themes = {t["id"]: t for t in (await http.get("/api/themes", headers=await staff(http))).json()}
    assert themes["saffron-gold"]["entitled"] and themes["ocean"]["entitled"]


async def test_premium_theme_needs_entitlement_and_a_entitlement_does_not_apply_to_b(http):
    b_themes = {t["id"]: t for t in (await http.get("/api/themes", headers=await staff(http, "billing", "pasta-lane"))).json()}
    assert b_themes["saffron-gold"]["is_premium"] and not b_themes["saffron-gold"]["entitled"]
    r = await brand(http, "pasta-lane", "saffron-gold")  # Spice Route owns it; Pasta Lane doesn't
    assert r.status_code == 403
    assert (await db.tenants.find_one({"slug": "pasta-lane"}))["theme_preset"] == "forest"
    assert (await brand(http, "pasta-lane", "ocean")).status_code == 200  # free presets always allowed
    assert (await brand(http, "pasta-lane", "forest")).status_code == 200
    try:
        r = await brand(http, "spice-route", "saffron-gold")
        assert r.status_code == 200 and r.json()["theme"]["id"] == "saffron-gold"
    finally:
        await brand(http, "spice-route", "terracotta")
    # an entitlement row for Tenant A is invisible to Tenant B's repository scope
    b_tid = (await db.tenants.find_one({"slug": "pasta-lane"}))["_id"]
    assert not await db.tenant_theme_entitlements.find_one({"tenant_id": b_tid, "theme_id": "saffron-gold"})


async def test_invalid_definitions_rejected_unknown_keys_ignored_and_values_sanitised(http):
    t = ThemeDefinition.model_validate(good(id="extra-keys", script="alert(1)", tokens={**good()["tokens"], "css": "x"}))
    assert "script" not in t.model_dump() and "css" not in t.model_dump()["tokens"]
    bad = [
        good(schema_version=2),
        good(type="HTML"),
        good(name="<script>alert(1)</script>"),
        good(tokens={**good()["tokens"], "colors": {**good()["tokens"]["colors"], "primary": "red; background:url(javascript:x)"}}),
        good(layout={"menu_card": "<div>", "header": "standard"}),
        good(assets={"header_image": "https://evil.example.com/x.png"}),
        good(tokens={**good()["tokens"], "radius": {"sm": 999}}),
        good(tokens={**good()["tokens"], "fonts": {"body": "url(x)"}}),
    ]
    for d in bad:
        with pytest.raises(ValidationError):
            ThemeDefinition.model_validate(d)
    # an invalid definition in the catalogue can't be selected
    await db.themes.replace_one({"_id": "broken"}, {**good(id="broken"), "_id": "broken", "tokens": {"colors": {"primary": "nope"}}}, upsert=True)
    assert (await brand(http, "pasta-lane", "broken")).status_code == 422
    assert (await brand(http, "pasta-lane", "no-such-theme")).status_code == 422
    assert "broken" not in [x["id"] for x in (await http.get("/api/themes", headers=await staff(http))).json()]
    await db.themes.delete_one({"_id": "broken"})


async def test_theme_change_shows_on_customer_menu_and_dashboard(http):
    params, _ = await fresh_table(http)
    try:
        assert (await brand(http, "spice-route", "saffron-gold")).status_code == 200
        theme = (await http.get("/api/public/menu", params=params)).json()["restaurant"]["theme"]
        assert theme["id"] == "saffron-gold" and theme["colors"]["primary"] == "#9A6B00"
        assert theme["layout"] == {"menu_card": "grid", "header": "banner"} and theme["fonts"]["body"] == "serif"
        me = (await http.get("/api/me", headers=await staff(http))).json()
        assert me["tenant_theme"]["id"] == "saffron-gold"  # same resolver for staff dashboards
        assert (await brand(http, "spice-route", "ocean", primary_color="#123456")).status_code == 200
        theme = (await http.get("/api/public/menu", params=params)).json()["restaurant"]["theme"]
        assert theme["id"] == "ocean" and theme["colors"]["primary"] == "#123456"  # tenant override applied by the resolver
    finally:
        await brand(http, "spice-route", "terracotta")


async def test_bill_pdf_uses_theme_colours(http):
    h = await staff(http)
    try:
        await brand(http, "spice-route", "saffron-gold")
        _, table, _, _ = await sample_table(http)
        b = (await complete(http, h, table)).json()
        pdf = (await http.get(f"/api/bills/{b['id']}/pdf", headers=h)).content
    finally:
        await brand(http, "spice-route", "terracotta")

    def used(hex_, op):
        c = HexColor(hex_)
        found = [tuple(round(float(x), 3) for x in m.split()) for m in re.findall(rb"([\d.]+ [\d.]+ [\d.]+) " + op, pdf)]
        return (round(c.red, 3), round(c.green, 3), round(c.blue, 3)) in found

    assert used("#9A6B00", rb"rg") and used("#2B1D0E", rb"rg") and used("#7A1F1F", rb"RG")  # primary, text, accent
    assert (await db.bills.find_one({"_id": b["id"]}))["restaurant"]["theme"]["id"] == "saffron-gold"  # snapshot on the bill
