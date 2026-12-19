"""MongoDB client + index creation.

Translates the SQL schema's unique constraints to MongoDB indexes:
- users: unique (tenant_id, email_lower) -- same email allowed across tenants (USR-02)
- tenants: unique slug (TEN-02)
Later milestones will add indexes for tables, sessions, orders, tickets, bills.
"""
from pymongo import AsyncMongoClient
from pymongo.errors import OperationFailure

from .config import settings

# PyMongo's native async client (replaces the deprecated Motor driver).
client = AsyncMongoClient(settings.mongo_url, tz_aware=False)
db = client[settings.db_name]


async def init_indexes() -> None:
    # TEN-02: tenant slug is globally unique
    await db.tenants.create_index("slug", unique=True)
    # USR-02: email unique per tenant (platform admins use tenant_id=null bucket)
    await db.users.create_index(
        [("tenant_id", 1), ("email_lower", 1)], unique=True
    )
    # S1 self sign-up: one free trial per email and per phone (only self-signed-up owners carry self_signup=True).
    await db.users.create_index("email_lower", unique=True, name="one_signup_per_email",
                                partialFilterExpression={"self_signup": True})
    await db.users.create_index("phone", unique=True, name="one_signup_per_phone",
                                partialFilterExpression={"self_signup": True})
    # S3a price plans: names unique (case-insensitive).
    await db.plans.create_index("name_lower", unique=True)
    # S2 one-time password links (stored hashed); expired ones are deleted by MongoDB.
    await db.user_tokens.create_index("token_hash", unique=True)
    await db.user_tokens.create_index("expires_at", expireAfterSeconds=0)
    await db.user_tokens.create_index([("user_id", 1), ("purpose", 1)])
    # USR-03 phone sign-in: a mobile number is unique within a restaurant.
    await db.users.create_index([("tenant_id", 1), ("phone", 1)], unique=True, name="phone_unique_per_tenant",
                                partialFilterExpression={"phone": {"$type": "string"}})
    # Email verification codes (stored hashed); MongoDB deletes each one once it has expired.
    await db.email_codes.create_index("expires_at", expireAfterSeconds=0)
    await db.email_codes.create_index([("user_id", 1), ("created_at", -1)])
    # Audit log index for recent-first queries + TTL (7 years)
    await db.audit_logs.create_index([("tenant_id", 1), ("created_at", -1)])
    # Logged-out token IDs; MongoDB deletes each entry once the token would have expired anyway.
    await db.revoked_tokens.create_index("expires_at", expireAfterSeconds=0)
    # Milestone 2: names unique per tenant (case-insensitive via name_lower).
    for coll in ("counters", "categories", "menu_items"):
        await db[coll].create_index([("tenant_id", 1), ("name_lower", 1)], unique=True)
    await db.menu_items.create_index([("tenant_id", 1), ("counter_id", 1)])
    # TBL-01/02: table numbers unique per tenant; QR tokens unique across ALL tenants.
    await db.tables.create_index([("tenant_id", 1), ("number", 1)], unique=True)
    await db.tables.create_index("qr_token", unique=True)
    # TBL-05: rotated-out tokens (the token itself is the _id, so it can never be reissued).
    await db.retired_tokens.create_index("tenant_id")
    # Milestones 3-4 (RULES.md #5):
    # one open session per table (partial unique index; expired/closed sessions are kept for billing)
    await db.table_sessions.create_index(
        [("tenant_id", 1), ("table_id", 1)], unique=True, name="one_open_session_per_table",
        partialFilterExpression={"status": "open"},
    )
    await db.table_sessions.create_index([("tenant_id", 1), ("status", 1), ("expires_at", 1)])
    # one idempotency key per tenant (claim collection + the order itself)
    await db.idempotency_keys.create_index([("tenant_id", 1), ("key", 1)], unique=True)
    await db.orders.create_index([("tenant_id", 1), ("idempotency_key", 1)], unique=True)
    # sequential order and ticket numbers per tenant (from `sequences`; uniqueness is the backstop)
    await db.orders.create_index([("tenant_id", 1), ("number", 1)], unique=True)
    await db.tickets.create_index([("tenant_id", 1), ("number", 1)], unique=True)
    await db.orders.create_index([("tenant_id", 1), ("session_id", 1)])
    await db.tickets.create_index([("tenant_id", 1), ("status", 1), ("counter_id", 1)])
    # Presence + groups: tickets are created once per order and counter; device tokens are stored hashed.
    await db.tickets.create_index([("tenant_id", 1), ("order_id", 1), ("counter_id", 1)], unique=True)
    await db.orders.create_index([("tenant_id", 1), ("state", 1)])
    await db.session_members.create_index([("tenant_id", 1), ("token_hash", 1)], unique=True)
    await db.session_members.create_index([("tenant_id", 1), ("session_id", 1), ("status", 1)])
    await db.files.create_index("tenant_id")
    # Milestone 5: sequential bill numbers; one live (ISSUED) bill per session.
    await db.bills.create_index([("tenant_id", 1), ("number", 1)], unique=True)
    await db.bills.create_index([("tenant_id", 1), ("session_id", 1)], unique=True, name="one_live_bill_per_session",
                                partialFilterExpression={"status": "ISSUED"})
    # Pay-first UPI: one payment per order, provider refs unique, each provider event processed once (idempotent webhooks).
    try:  # M7: several attempts per order (retry); replaces the old one-payment-per-order index
        await db.online_payments.drop_index("tenant_id_1_order_id_1")
    except OperationFailure:
        pass
    await db.online_payments.create_index([("tenant_id", 1), ("order_id", 1), ("attempt", 1)], unique=True)
    await db.online_payments.create_index([("tenant_id", 1), ("order_id", 1), ("retry_key", 1)], unique=True,
                                          partialFilterExpression={"retry_key": {"$type": "string"}})
    await db.online_payments.create_index([("provider", 1), ("provider_ref", 1)], unique=True)
    await db.online_payments.create_index([("tenant_id", 1), ("status", 1), ("expires_at", 1)])
    await db.payment_events.create_index([("tenant_id", 1), ("provider", 1), ("event_id", 1)], unique=True)
    # Themes: one entitlement per tenant and theme.
    await db.tenant_theme_entitlements.create_index([("tenant_id", 1), ("theme_id", 1)], unique=True)
