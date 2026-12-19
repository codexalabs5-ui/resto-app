"""FastAPI entrypoint. Mounted by uvicorn as `server:app`.

All API routes are mounted under /api (ingress rule). Health probe is at root.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, APIRouter
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app_core.config import assert_production_safe, settings
from app_core.db import client as mongo_client, init_indexes
from app_core.routes_auth import router as auth_router, limiter as auth_limiter
from app_core.routes_branding import router as branding_router
from app_core.routes_menu import router as menu_router
from app_core.routes_bills import router as bills_router
from app_core.routes_payments import dev_router as mock_upi_dev_router, router as payments_router
from app_core.sweep import start_scheduler
from app_core.themes import install_builtin_themes
from app_core.routes_orders import router as orders_router
from app_core.routes_tables import router as tables_router
from app_core.routes_accounts import router as accounts_router
from app_core.routes_platform import router as platform_router
from app_core.routes_signup import router as signup_router
from app_core.routes_tenants import router as tenants_router
from app_core.routes_users import router as users_router


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("restaurant-ecosystem")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_indexes()
    await install_builtin_themes()
    sched = start_scheduler()
    logger.info("Indexes, built-in themes and the expiry sweep initialized")
    yield
    sched.shutdown(wait=False)
    await mongo_client.close()


assert_production_safe(settings)  # production refuses mock payments, the dev page and placeholder secrets
app = FastAPI(title="Restaurant Ecosystem API", lifespan=lifespan)
app.state.limiter = auth_limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Health (not under /api so pod probes don't need auth)
@app.get("/health", include_in_schema=False)
@app.head("/health", include_in_schema=False)
async def health():
    return {"status": "ok"}

# Mount API routes
api = APIRouter(prefix="/api")
api.include_router(auth_router, tags=["auth"])
api.include_router(signup_router, tags=["signup"])
api.include_router(accounts_router, tags=["accounts"])
api.include_router(tenants_router, tags=["tenants"])
api.include_router(platform_router, tags=["platform"])
api.include_router(users_router, tags=["users"])
api.include_router(menu_router, tags=["menu"])
api.include_router(tables_router, tags=["tables"])
api.include_router(branding_router, tags=["branding"])
api.include_router(orders_router, tags=["orders"])
api.include_router(bills_router, tags=["bills"])
api.include_router(payments_router, tags=["payments"])
if settings.mock_upi_dev_page:  # dev-only mock payment page; off in production
    api.include_router(mock_upi_dev_router, tags=["dev"])


@api.get("/")
async def api_root():
    return {"service": "restaurant-ecosystem", "milestone": 6}


app.include_router(api)

# CORS: only the exact web origins in CORS_ORIGINS, with credentials so the web
# app's session cookie is accepted. Native apps are not subject to CORS.
app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=settings.cors_origins,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    # X-Device-Token: the customer QR pages send it on every call after the first order (presence / groups).
    allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Device-Token"],
)
