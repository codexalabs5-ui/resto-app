"""Test fixtures: isolated test database, seeded once per session.

Tests run in-process against the ASGI app (httpx ASGITransport), so no
running server is needed:  cd backend && pytest -q
"""
import os

# Must be set before app_core is imported (settings read at import time).
import tempfile  # noqa: E402

os.environ["LOCAL_STORAGE_DIR"] = tempfile.mkdtemp(prefix="re_test_storage_")
os.environ["DB_NAME"] = f"restaurant_ecosystem_test_{os.environ.get('PYTEST_XDIST_WORKER', 'main')}"

import pytest  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app_core.db import client as mongo_client  # noqa: E402
from app_core import ratelimit as public_limits  # noqa: E402
from app_core.routes_auth import limiter  # noqa: E402
from app_core.seed import seed  # noqa: E402
from server import app  # noqa: E402

def pytest_collection_modifyitems(config, items):
    """Plain `pytest` is offline: tests marked `integration` run only with `-m integration`."""
    if any(m in (config.getoption("-m") or "") for m in ("integration", "curl")):
        return
    offline = [i for i in items if not i.get_closest_marker("integration")]
    skipped = [i for i in items if i.get_closest_marker("integration")]
    if skipped:
        config.hook.pytest_deselected(items=skipped)
        items[:] = offline


PASSWORDS = {"owner": "Owner123!", "admin": "Admin123!", "billing": "Billing123!", "counter1": "Counter123!", "counter2": "Counter123!"}


@pytest.fixture(scope="session")
async def seeded_db():
    await mongo_client.drop_database(os.environ["DB_NAME"])
    await seed()
    yield
    await mongo_client.drop_database(os.environ["DB_NAME"])


@pytest.fixture(autouse=True)
def reset_rate_limit():
    limiter.reset()
    public_limits.reset()
    yield


@pytest.fixture
async def http(seeded_db):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def login(http: AsyncClient, email: str, password: str, slug: str | None) -> str:
    r = await http.post("/api/auth/login", json={"email": email, "password": password, "tenant_slug": slug})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


async def login_as(http: AsyncClient, who: str, slug: str) -> str:
    return await login(http, f"{who}@{slug}.example.com", PASSWORDS[who], slug)


async def login_super(http: AsyncClient) -> str:
    return await login(http, "superadmin@platform.example.com", "Super123!", None)


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}
