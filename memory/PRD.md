# PRD — Restaurant Ecosystem

## Original problem statement
A multi-tenant QR ordering platform for restaurants (spec: Requirements Specification v0.1, Test Case Outline, restaurant_ecosystem_schema.sql). Each tenant has its own branding, users, menu, tables and payment settings.
- Customers scan a table QR. It opens a public web URL `/r/<slug>?t=<token>` with no app install.
- Orders split into tickets per counter.
- Billing merges a table session into one bill.
- Payments: UPI pay-first through a mock PaymentProvider, or pay later.

## User choices
- **Stack:** Expo Router (native + web) + FastAPI + MongoDB.
- **Tenant isolation:** one data-access layer, enforced with unique and partial indexes.
- **Customer flow:** web only, through a deep link.
- **Integrations:** Emergent Object Storage behind a StorageProvider interface (S3-compatible); mock PaymentProvider.
- **Auth:** email + password with bcrypt, per tenant. No Google login.
- **Delivery:** one milestone at a time; wait for "next" between milestones.
- **Engineering rules:**
  - Prefer standard libraries; post a library-check table at the start of each milestone.
  - No AI or platform SDKs at runtime.
  - Keep DEPENDENCIES.md and DEVIATIONS.md up to date.
  - The project must run locally and be exportable.

## Personas
Customer (no login), Counter staff, Billing admin, Tenant owner/admin, Platform super-admin.

## Architecture
- `backend/app_core`: config, db (indexes), models, auth (passlib bcrypt + python-jose JWT; RBAC; user and tenant re-checked on every request), repository (TenantRepo / PlatformRepo, the only access path to tenant data), routes_auth / routes_tenants / routes_users, seed.
- `frontend/app`: login; (app) shell with a sidebar at width ≥ 768; (tabs) Orders / Menu / Tables / More on phones; stack screens Billing, Users, Branding, Settings, Restaurants.

## Implemented
### Cleanup pass, after Milestone 1 (2026-06)
- python-jose → PyJWT, passlib → bcrypt 5 directly, Motor → PyMongo AsyncMongoClient; fastapi 0.143.3 / uvicorn 0.54.0.
- requirements.txt now lists 9 direct pins; requirements-dev.txt holds test packages; 8 unused frontend packages removed; image-size pinned to 2.0.3.
- Integration tests are marked `integration`, so plain `pytest` is offline (18 tests); `pytest -m integration` runs 9.
- Added RELEASE_CHECKLIST.md and DEVIATIONS D-13 (web cookie recommendation), D-14 (audit), D-15 (transitive pins).
- Testing agent iteration_2: all pass.

### Secure web login (2026-06)
- Web: HttpOnly/Secure/SameSite=Strict cookie session + CSRF header bound to the signed JWT. Native: bearer + SecureStore (unchanged).
- CORS restricted to `CORS_ORIGINS` with credentials; logout revokes the token server-side (`revoked_tokens`, TTL).
- 9 new offline tests (27 offline in total) plus the 9 integration tests.

### Milestone 2 (2026-06)
- Counters, categories, menu items (integer paise, 5% or 18% GST, veg/non-veg, image, availability, counter); full CRUD API and screens.
- Tables with 144-bit QR tokens, QR PNG, branded A4 PDF sheet, token rotation (old token reports "rotated"), public resolve endpoint.
- StorageProvider (local / S3), logo and photo uploads checked with Pillow, branding presets plus colour and font overrides applied app-wide.
- Staff management (add, edit, deactivate, assign counters); counter staff see only their counters and items.
- Seed: 3 + 2 counters, 22 items per tenant, 8 tables each.
- Tests: 50 offline (23 new).
### Milestone 5: billing (2026-06)
- Invalid-token limit blocks only /public/resolve. Complete order -> one bill per session (lock + unique index), sequential bill numbers, GST per line/rate, service charge, round-off, per-person shares, paid/balance.
- Void + re-issue (audited), order/item cancel with reason, counter payments (cash/UPI/card), branded PDF, WhatsApp/SMS/signed expiring link. Seeded paid bills. Billing screen: open/overdue tables, Complete order, bills list.
### Pre-M5: fixes, presence, group tables (2026-06)
- Rate limits keyed by IP + table token; strict per-IP limit on invalid tokens. Random public file names. Expired-session scan handling.
- Presence (CUS-09/TEN-07/ORD-08): tenant geofence (lat/lng, radius 30-500 m, mode OFF / GEOFENCE_THEN_STAFF / STAFF_ALWAYS); server decides; AWAITING_CONFIRMATION orders + staff queue (confirm once / reject with reason, audited); device tokens; no coordinates stored.
- Groups (CUS-10/11, ORD-09): HOST/GUEST members, join requests with host banner, 90 s escalation to staff, 4-digit join code (10 min, 5 tries), remove guest, staff reassign host, per-person totals.
- Theme foundation (Part 4) deferred to Milestone 5 by user.
### Milestones 3 + 4 (2026-06)
- M2 follow-ups: DB unique-index tests (names, table numbers, QR tokens); `/public/resolve` rate-limited with one generic 404.
- Customer web `/r/<slug>?t=` (menu with branding, search, category/veg filters, cart, notes, GST-inclusive totals) and `/r/<slug>/orders` (status, re-order).
- Pay-later orders: idempotent (client key, parallel-safe), server pricing, one open session per table (expiry default 5 h, expired flagged to billing), master order + one ticket per counter, per-tenant sequential numbers.
- Counter dashboard (New/Preparing/Ready/Served, optimistic with rollback, chime) and billing order view, live via SSE with polling fallback; session length setting.
- Seed: open sessions with mixed statuses and an expired one. Tests: 68 offline.
### Milestone 1 — 2026-06
- Auth: login (rate-limited 10/min), me, logout; JWT 8h.
- Tenants: create, list, get, suspend, reactivate (super-admin) with audit log.
- Users: list, create, get, deactivate, delete (owner/admin).
- Dashboard shell with role-based navigation, users list, restaurants grid, settings, no-access guard.
- Seed: 2 tenants with 5 users each, plus 1 super-admin.
- Tests: 18 pytest tests plus 9 live integration tests, all passing. Frontend E2E passed (iteration_1).
- Requirement IDs covered: TEN-01, TEN-05 (staff side), USR-01 (API side), USR-03 (email), USR-04, PLT-01, NFR-01, NFR-05 (login throttle), NFR-08 (shell).

## Backlog
- **P0, Milestone 2:**
  - Branding: logo upload via object storage, theme presets (TEN-02/03/04/06).
  - Counters, categories and items with 5% / 18% tax (MNU-01..05).
  - Tables with unique tokens and rotation; QR PNG and PDF sheet (TBL-01..05).
  - Users management UI.
  - Seed 8 tables and 20+ items per tenant.
- **P0, Milestone 5:** mock UPI PaymentProvider with signed, idempotent webhooks; billing, bill PDF and share links (PAY-*, BIL-*).
- **P1:** password reset (USR-05), phone login, platform usage stats (PLT-02), Redis rate limiting, restricted CORS.

## Milestone 6 (done)
- A: service_charge_taxable (GST on service charge at highest item rate).
- B: Pay-first UPI via PaymentProvider + MockUpiProvider (HMAC webhooks, dev mock page /api/dev/mock-upi/<ref>), payment modes, expiry, flags (mismatch / paid after expiry), refunds, prepaid credited on bill.
- C: Theme foundation: versioned definitions in `themes`, one resolver (menu, /me, bill PDF), premium + tenant_theme_entitlements (Saffron Gold → Spice Route).
- D: Seed: Spice Route table 5 paid pay-first order, table 6 awaiting payment.
