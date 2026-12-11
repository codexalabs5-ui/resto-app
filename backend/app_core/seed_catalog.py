"""Milestone 2 seed: logo placeholder, counters, categories, 20+ menu items, 8 tables per tenant.

Idempotent: everything is upserted by its per-tenant unique key. Prices are integer paise.
"""
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from .db import db
from .models import new_id, utcnow
from .routes_tables import new_token, qr_url
from .storage import CONTENT_TYPES, LEGACY_KEY_RE, get_storage, new_key

# (name, category, counter, price in paise, tax %, veg, description)
CATALOG = {
    "spice-route": {
        "counters": ["Indian", "Italian", "Bar"],
        "categories": ["Starters", "Mains", "Breads", "Pasta & Pizza", "Desserts", "Drinks"],
        "items": [
            ("Paneer Tikka", "Starters", "Indian", 28000, 5, True, "Char-grilled cottage cheese, mint chutney"),
            ("Chicken 65", "Starters", "Indian", 32000, 5, False, "Crisp fried chicken, curry leaves"),
            ("Hara Bhara Kebab", "Starters", "Indian", 24000, 5, True, "Spinach and pea patties"),
            ("Bruschetta", "Starters", "Italian", 22000, 5, True, "Tomato, basil, garlic on sourdough"),
            ("Butter Chicken", "Mains", "Indian", 42000, 5, False, "Tandoori chicken in tomato-butter gravy"),
            ("Dal Makhani", "Mains", "Indian", 29000, 5, True, "Slow-cooked black lentils"),
            ("Mutton Rogan Josh", "Mains", "Indian", 48000, 5, False, "Kashmiri-style lamb curry"),
            ("Palak Paneer", "Mains", "Indian", 31000, 5, True, "Cottage cheese in spinach gravy"),
            ("Veg Biryani", "Mains", "Indian", 30000, 5, True, "Basmati, vegetables, saffron"),
            ("Butter Naan", "Breads", "Indian", 6000, 5, True, ""),
            ("Garlic Naan", "Breads", "Indian", 7000, 5, True, ""),
            ("Tandoori Roti", "Breads", "Indian", 4000, 5, True, ""),
            ("Margherita Pizza", "Pasta & Pizza", "Italian", 38000, 5, True, "San Marzano tomato, mozzarella"),
            ("Penne Arrabbiata", "Pasta & Pizza", "Italian", 34000, 5, True, "Spicy tomato sauce"),
            ("Chicken Alfredo", "Pasta & Pizza", "Italian", 39000, 5, False, "Fettuccine, cream, parmesan"),
            ("Gulab Jamun", "Desserts", "Indian", 12000, 5, True, "Two pieces, warm"),
            ("Tiramisu", "Desserts", "Italian", 26000, 5, True, ""),
            ("Masala Chaas", "Drinks", "Bar", 9000, 5, True, "Spiced buttermilk"),
            ("Fresh Lime Soda", "Drinks", "Bar", 11000, 18, True, "Aerated, sweet or salted"),
            ("Cola (330 ml)", "Drinks", "Bar", 9000, 18, True, "Aerated soft drink"),
            ("Virgin Mojito", "Drinks", "Bar", 19000, 18, True, "Mint, lime, soda"),
            ("Cold Coffee", "Drinks", "Bar", 17000, 5, True, ""),
        ],
    },
    "pasta-lane": {
        "counters": ["Kitchen", "Bar"],
        "categories": ["Antipasti", "Pasta", "Pizza", "Dolci", "Drinks"],
        "items": [
            ("Garlic Bread", "Antipasti", "Kitchen", 16000, 5, True, ""),
            ("Caprese Salad", "Antipasti", "Kitchen", 26000, 5, True, "Tomato, mozzarella, basil"),
            ("Arancini", "Antipasti", "Kitchen", 24000, 5, True, "Fried risotto balls"),
            ("Chicken Wings", "Antipasti", "Kitchen", 29000, 5, False, "Herb and lemon"),
            ("Spaghetti Carbonara", "Pasta", "Kitchen", 38000, 5, False, "Egg, pecorino, bacon"),
            ("Penne Pesto", "Pasta", "Kitchen", 33000, 5, True, "Basil pesto, pine nuts"),
            ("Lasagne", "Pasta", "Kitchen", 42000, 5, False, "Beef ragù, béchamel"),
            ("Aglio e Olio", "Pasta", "Kitchen", 28000, 5, True, "Garlic, chilli, olive oil"),
            ("Mushroom Risotto", "Pasta", "Kitchen", 36000, 5, True, ""),
            ("Prawn Linguine", "Pasta", "Kitchen", 49000, 5, False, "Prawns, cherry tomato"),
            ("Margherita", "Pizza", "Kitchen", 34000, 5, True, ""),
            ("Pepperoni", "Pizza", "Kitchen", 42000, 5, False, ""),
            ("Quattro Formaggi", "Pizza", "Kitchen", 44000, 5, True, "Four cheeses"),
            ("Diavola", "Pizza", "Kitchen", 43000, 5, False, "Spicy salami, chilli"),
            ("Panna Cotta", "Dolci", "Kitchen", 22000, 5, True, ""),
            ("Tiramisu", "Dolci", "Kitchen", 25000, 5, True, ""),
            ("Affogato", "Dolci", "Bar", 19000, 5, True, "Espresso over gelato"),
            ("Espresso", "Drinks", "Bar", 12000, 5, True, ""),
            ("Cappuccino", "Drinks", "Bar", 15000, 5, True, ""),
            ("Sparkling Water", "Drinks", "Bar", 10000, 18, True, "Aerated, 500 ml"),
            ("Italian Soda", "Drinks", "Bar", 16000, 18, True, "Aerated, blood orange"),
            ("Lemon Iced Tea", "Drinks", "Bar", 14000, 5, True, ""),
        ],
    },
}


def _logo_png(letter: str, color: str) -> bytes:
    img = Image.new("RGB", (256, 256), color)
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=150)
    draw.text((128, 128), letter, fill="white", font=font, anchor="mm")
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


async def _upsert(coll: str, key: dict, doc: dict) -> dict:
    existing = await db[coll].find_one(key)
    if existing:
        return existing
    doc = {"_id": new_id(), **key, **doc, "created_at": utcnow()}
    await db[coll].insert_one(doc)
    return doc


async def _store_file(tid: str, data: bytes, ext: str) -> str:
    key = new_key(ext)
    get_storage().put(key, data, CONTENT_TYPES[ext])
    await db.files.insert_one({"_id": key, "tenant_id": tid, "created_at": utcnow()})
    return key


async def _migrate_legacy_keys(tid: str) -> None:
    """Old keys were t/<tenant_id>/<hex>.ext; copy them to random public names (idempotent)."""
    storage = get_storage()
    for coll, field in (("tenants", "logo_key"), ("menu_items", "image_key")):
        scope = {"_id": tid} if coll == "tenants" else {"tenant_id": tid}
        async for doc in db[coll].find({**scope, field: {"$regex": "^t/"}}):
            old = doc[field]
            data = storage.get(old) if LEGACY_KEY_RE.match(old) else None
            key = await _store_file(tid, data, old.rsplit(".", 1)[1]) if data else None
            await db[coll].update_one({"_id": doc["_id"]}, {"$set": {field: key}})


async def seed_catalog(tenant: dict) -> list[str]:
    """Returns the customer QR URL for every table."""
    data = CATALOG[tenant["slug"]]
    tid = tenant["_id"]
    await _migrate_legacy_keys(tid)
    tenant = await db.tenants.find_one({"_id": tid})
    if not tenant.get("logo_key"):
        key = await _store_file(tid, _logo_png(tenant["name"][0], tenant["primary_color"]), "png")
        await db.tenants.update_one({"_id": tid}, {"$set": {"logo_key": key, "font": tenant.get("font", "system")}})

    counters = {n: await _upsert("counters", {"tenant_id": tid, "name_lower": n.lower()}, {"name": n, "active": True}) for n in data["counters"]}
    cats = {n: await _upsert("categories", {"tenant_id": tid, "name_lower": n.lower()}, {"name": n, "sort_order": i})
            for i, n in enumerate(data["categories"])}
    for name, cat, counter, price, tax, veg, desc in data["items"]:
        await _upsert("menu_items", {"tenant_id": tid, "name_lower": name.lower()}, {
            "name": name, "description": desc, "category_id": cats[cat]["_id"], "counter_id": counters[counter]["_id"],
            "price_paise": price, "tax_rate": tax, "is_veg": veg, "available": True, "image_key": None,
        })
    urls = []
    for n in range(1, 9):
        t = await _upsert("tables", {"tenant_id": tid, "number": n}, {"name": None, "active": True, "qr_token": new_token(), "token_rotated_at": None})
        urls.append(f"Table {n}: {qr_url(tenant['slug'], t['qr_token'])}")

    # counter1 -> first counter, counter2 -> second (USR-02: counter staff see only their counters)
    names = data["counters"]
    for i, who in enumerate(("counter1", "counter2")):
        await db.users.update_one({"tenant_id": tid, "email_lower": f"{who}@{tenant['slug']}.example.com"},
                                  {"$set": {"counter_ids": [counters[names[i]]["_id"]]}})
    return urls
