# Restaurant Ecosystem

A multi-tenant QR ordering platform for restaurants.
- **Backend:** FastAPI + MongoDB
- **Staff dashboard:** Expo Router (one codebase for iOS, Android and web)
- **Customer QR menu:** web route, no app install (from Milestone 3)

## Status: Milestone 7 (auth, menu, tables/QR, customer ordering, presence + groups, billing + PDF, pay-first UPI with a mock provider, theme foundation, polish)

## Run locally

Requirements: Python 3.11, Node 20 with Yarn 1, and MongoDB 6+ running on localhost:27017.

### Backend
```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt          # runtime only (direct packages, see DEPENDENCIES.md)
cp .env.example .env                     # then set JWT_SECRET and MOCK_UPI_WEBHOOK_SECRET: openssl rand -hex 32
python -m app_core.seed                  # dev only (refused when APP_ENV=production); prints logins + table QR links
uvicorn server:app --host 0.0.0.0 --port 8001 --reload
```

### Tests
```bash
cd backend
pip install -r requirements-dev.txt      # adds pytest, pytest-asyncio, pytest-xdist, httpx

# Unit/API tests: 133 tests, offline. Needs only a local MongoDB (no server running).
# Uses throwaway restaurant_ecosystem_test_* databases, dropped afterwards.
pytest

# Integration tests: 16 tests against a running server (seeded), marked `integration`
# (9 general + 7 cookie checks also marked `curl`; run `-m curl` separately to stay under the login rate limit).
# Plain `pytest` skips them; run them explicitly:
EXPO_PUBLIC_BACKEND_URL=http://localhost:8001 pytest -m integration
```
`pytest.ini` runs tests on 2 parallel workers (`-n 2`); use `pytest -n 0` to run serially.

### Frontend
```bash
cd frontend
yarn install
cp .env.example .env            # EXPO_PUBLIC_BACKEND_URL=http://localhost:8001
yarn web                        # browser dashboard (sidebar layout)
yarn start                      # Expo Go / simulators (bottom tabs on phones)
yarn lint && npx tsc --noEmit   # frontend checks
```

## Layout
```
backend/
  server.py                    FastAPI app (all routes under /api), lifespan: indexes, themes, expiry scheduler, production guard
  app_core/config.py           env settings (fail fast) + production_problems() startup guard
  app_core/db.py               Mongo client + unique indexes (RULES #5)
  app_core/repository.py       TenantRepo (the ONLY tenant data access), PublicRepo, PlatformRepo, CatalogRepo (themes)
  app_core/auth.py             bcrypt, JWT, cookie+CSRF / bearer sessions, roles
  app_core/orders.py           sessions, idempotent ordering, per-counter tickets, release rules
  app_core/presence.py         geofence check, device tokens, host/guest groups
  app_core/billing.py          complete -> one bill, void/re-issue, payments, refunds, share links
  app_core/payment_provider.py PaymentProvider interface + MockUpiProvider (HMAC webhooks)
  app_core/payments.py         pay-first UPI: expiry, webhooks, flags, retry
  app_core/themes.py           versioned theme definitions + the one resolver
  app_core/sweep.py            APScheduler expiry sweep
  app_core/pdf_bill.py         bill PDF (reportlab)
  app_core/routes_*.py         HTTP routes (auth, tenants, users, menu, tables, branding/themes, orders, bills, payments)
  app_core/seed*.py            development demo data
  tests/                       offline pytest suite (tenant isolation on every resource)
frontend/
  app/login.tsx                staff login (demo chips only in dev builds with EXPO_PUBLIC_SHOW_DEMO_ACCOUNTS=true)
  app/r/[slug]/                customer web pages: menu (/r/<slug>?t=<token>) and order status
  app/(app)/(tabs)/            Orders (counter board), Menu, Tables, More
  app/(app)/*.tsx              Billing, Users, Branding, Settings, Restaurants
  src/api.ts, auth.tsx         API client, session handling
  src/theme.ts                 design tokens + applies the resolved tenant theme
  src/components/              shared UI (forms, bills, queue, groups, customer header)
```

## API (Milestone 1)
| Method | Path | Roles |
|---|---|---|
| POST | /api/auth/login | public (rate-limited). Body `mode`: `"bearer"` (native: token in body) or `"cookie"` (web: HttpOnly cookie + `csrf_token`) |
| POST | /api/auth/logout | any staff. Revokes the token and clears the cookie |
| GET | /api/me | any staff |
| GET/POST | /api/users | owner, admin |
| GET/DELETE | /api/users/{id} | owner, admin |
| POST | /api/users/{id}/deactivate | owner, admin |
| GET/POST/PATCH/DELETE | /api/counters, /api/categories, /api/menu-items | read: staff (counter staff see only their counters/items); write: owner, admin |
| GET/POST/PATCH | /api/tables; POST /api/tables/{id}/rotate-token | read: owner, admin, billing; write: owner, admin |
| GET | /api/tables/{id}/qr.png, /api/tables/qr-sheet.pdf | owner, admin, billing |
| GET | /api/public/resolve?slug=&t= | public (customer QR check) |
| POST | /api/uploads/images; GET /api/files/{key} | upload: owner, admin; read: public |
| GET/PUT | /api/branding | read: staff; write: owner, admin |
| PATCH | /api/users/{id} (name, role, counter_ids, disabled) | owner, admin |
| GET/POST | /api/tenants | platform_super_admin |
| GET | /api/tenants/{id} | platform_super_admin |
| POST | /api/tenants/{id}/suspend, /reactivate | platform_super_admin |

Demo logins are in `memory/test_credentials.md`. See also `DEPENDENCIES.md`, `DEVIATIONS.md` and `RELEASE_CHECKLIST.md`.

## Sessions
- **Native apps:** JWT in the device keychain (expo-secure-store), sent as `Authorization: Bearer`.
- **Web:** JWT in an `HttpOnly; Secure; SameSite=Strict; Path=/api` cookie (`re_session`). Every POST/PUT/PATCH/DELETE must send `X-CSRF-Token` (from the login or `/me` response). The web client calls `fetch` with `credentials: "include"`.
- **CORS:** only the origins in `CORS_ORIGINS`, with credentials. See DEVIATIONS D-13 for how cookies work across origins.

## Secrets
- Real configuration lives in `backend/.env` and `frontend/.env`. Both are git-ignored, so start from the committed `.env.example` templates.
- The demo passwords in `app_core/seed.py`, the tests and the login-screen demo chips are deliberately public seed data. Never use them for real accounts.
- Secret scan before pushing (it should print nothing):
  ```bash
  SECRET=$(grep ^JWT_SECRET backend/.env | cut -d'"' -f2)
  (git ls-files; git ls-files --others --exclude-standard) | xargs grep -l -F "$SECRET"
  ```
