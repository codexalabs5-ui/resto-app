# DEPENDENCIES

Backend: direct dependencies are pinned exactly in `backend/requirements.txt` (runtime) and `backend/requirements-dev.txt` (tests).
Frontend: `frontend/package.json` + committed `frontend/yarn.lock`.

## Backend runtime (`requirements.txt`)

| Library | Version | License | Purpose |
|---|---|---|---|
| fastapi | 0.143.3 | MIT | HTTP API framework (pulls in starlette 1.8.0) |
| uvicorn | 0.54.0 | BSD-3-Clause | ASGI server (`uvicorn server:app`) |
| pydantic | 2.14.1 | MIT | Request/response validation |
| email-validator | 2.3.0 | Unlicense | Required by pydantic `EmailStr` |
| pymongo | 4.19.0 | Apache-2.0 | MongoDB driver, native async client (`AsyncMongoClient`) |
| PyJWT | 2.15.1 | MIT | JWT signing/verification (HS256 allow-list; signature, iss, aud, exp, iat, sub required) |
| bcrypt | 5.0.0 | Apache-2.0 | Password hashing, cost 12 |
| slowapi | 0.1.10 | MIT | Login rate limiting |
| python-dotenv | 1.2.4 | BSD-3-Clause | Load `.env` |

| segno | 1.6.6 | BSD-3-Clause | Table QR code PNGs (TBL-02) |
| reportlab | 5.0.1 | BSD | Printable QR sheet PDF, using its built-in QR widget (TBL-04) |
| pillow | 12.3.0 | MIT-CMU | Checks that uploads really are PNG/JPEG/WebP; seed logo placeholder |
| python-multipart | 0.0.32 | Apache-2.0 | Multipart uploads in FastAPI |
| boto3 | 1.43.114 | Apache-2.0 | S3-compatible `StorageProvider` (AWS S3 / R2 / MinIO) |
| limits | 5.8.0 | MIT | Strict per-IP budget for failed QR lookups (already a slowapi dependency, now used directly) |
| sse-starlette | 3.5.0 | BSD-3-Clause | Server-sent events for live counter/billing dashboards (pings, disconnects) |
| apscheduler | 3.11.3 | MIT | Background expiry sweep (unpaid UPI orders, table sessions), `AsyncIOScheduler` interval job (M7) |

## Backend test-only (`requirements-dev.txt`)

| Library | Version | License | Purpose |
|---|---|---|---|
| pytest | 9.1.1 | MIT | Test runner |
| pytest-asyncio | 1.4.0 | Apache-2.0 | Async tests |
| pytest-xdist | 3.8.0 | MIT | Parallel runs (`pytest.ini` uses `-n 2`) |
| httpx | 0.28.1 | BSD-3-Clause | In-process ASGI client + live integration client |

Removed in the cleanup pass: python-jose, passlib, motor, plus every base-image package (emergentintegrations, boto3, pandas, numpy, requests, etc.).

## Frontend (Expo / React Native, also runs on web)

| Library | Version | License | Purpose |
|---|---|---|---|
| expo | 57.0.29 | MIT | App runtime |
| expo-router | 57.0.27 | MIT | File-based routing (native + web) |
| react / react-native | 19.2.3 / 0.86.3 | MIT | UI runtime |
| react-dom / react-native-web | 19.2.3 / 0.21.2 | MIT | Web output of the same screens |
| @expo/metro-runtime | 57.0.17 | MIT | Required by expo-router on web |
| expo-constants / expo-linking | 57.0.22 / 57.0.13 | MIT | Required peers of expo-router |
| react-native-screens / react-native-safe-area-context | 4.26.2 / 5.7.0 | MIT | Navigation + safe areas |
| react-native-gesture-handler | 2.32.0 | MIT | Gestures (root wrapper) |
| react-native-reanimated / react-native-worklets | 4.5.1 / 0.10.1 | MIT | Skeleton animation (worklets is a required peer) |
| react-native-keyboard-controller | 1.21.9 | MIT | Keyboard-aware login form |
| @tanstack/react-query | 5.102.8 | MIT | Data fetching / caching |
| react-hook-form / zod / @hookform/resolvers | 7.90.0 / 4.6.7 / 5.9.1 | MIT | Forms + schema validation |
| expo-secure-store / @react-native-async-storage/async-storage | 57.0.4 / 2.2.0 | MIT | Token storage via `src/utils/storage` |
| @react-native-vector-icons/material-design-icons / common | 13.1.5 / 13.0.4 | MIT (icon font Apache-2.0) | Icons (common is a required peer) |
| expo-font | 57.0.4 | MIT | Required peer of the icon package; custom fonts later |
| expo-image-picker / expo-sharing | 57.0.20 / 57.0.23 | MIT | Pick logo/menu photos; share downloaded QR/PDF on phones |
| expo-image / expo-linear-gradient / expo-haptics | 57.0.5 / 57.0.2 / 57.0.3 | MIT | Images, gradient scrim, haptics |
| expo-location | 57.0.21 | MIT | "Use my current location" for the restaurant geofence (staff settings only; customers use the browser API) |
| expo-audio | 57.0.5 | MIT | New-ticket chime on the counter dashboard (microphone permission disabled) |
| expo-splash-screen / expo-system-ui | 57.0.10 / 57.0.4 | MIT | Splash screen, system UI colour scheme |

Removed in the cleanup pass (no imports): date-fns, dayjs, expo-blur, expo-status-bar, expo-symbols (still installed transitively by expo-router), expo-web-browser, react-native-dotenv, react-native-webview.
Security resolution: `image-size` is pinned to 2.0.3 via `resolutions` (CVE-2025-71329 / CVE-2025-71330). Metro's call pattern was verified against 2.0.3.

## Custom code (and why)

| Piece | Size | Why custom |
|---|---|---|
| `app_core/repository.py` (TenantRepo / PlatformRepo) | ~100 lines | MongoDB has no Row-Level Security. A single scoping layer is the replacement and has to match our own data model. No library does this. |
| `app_core/auth.py` (whole file) | 152 lines, 114 non-blank/non-comment | Thin wrappers: `hash_password`/`verify_password` call bcrypt directly (2 lines each); `issue_access_token`/`current_user` call PyJWT; `require_roles` is a role check. `current_user` re-reads the user and tenant on every request so deactivation and suspension apply immediately (security-sensitive). |
| Web session cookie + CSRF check (inside `auth.py`) | ~35 lines | Cookie set/clear uses Starlette's `set_cookie`/`delete_cookie`; the CSRF secret comes from stdlib `secrets` and is compared with `hmac.compare_digest`. Custom because FastAPI has no built-in CSRF, and the available packages (fastapi-csrf-protect, starlette-csrf) are small single-maintainer double-submit-cookie middlewares that would also apply to bearer clients. Binding the secret into the signed JWT avoids a second cookie. No new dependency. |
| `app_core/money.py` | ~35 lines | Integer-paise GST maths, half-up rounding, `(amount*rate+50)//100`. A thin wrapper; no float or Decimal needed. |
| `app_core/storage.py` | ~80 lines | `StorageProvider` interface plus local and S3 (boto3) implementations, as RULES.md #4 requires. |
| Token revocation on logout (`routes_auth.py` + `db.py`) | ~10 lines | One Mongo collection with a TTL index; no library needed. |
| `app_core/live.py` event broker | ~45 lines | In-process fan-out of "ticket changed" events to SSE clients; the transport itself is sse-starlette. |
| `app_core/orders.py` ordering service | ~200 lines | App rules: sessions, idempotency claim, per-counter split, ticket state machine. No library fits. |
| `app_core/presence.py` presence + groups | ~230 lines | App rules: haversine geofence decision, device tokens (PyJWT), join requests, join code, host. No library fits. |
| `app_core/billing.py` billing rules | ~230 lines | Bill merge maths, exactly-once completion, void/re-issue, payments, signed share links (PyJWT). App rules; no library fits. |
| `app_core/pdf_bill.py` bill PDF | ~110 lines | Layout on reportlab (already a dependency). |
| `app_core/payment_provider.py` + `payments.py` | ~90 + ~200 lines | `PaymentProvider` interface (RULES #4), mock UPI gateway, release/expiry/flag/retry rules. HMAC via Python's standard `hmac`. App rules; no library fits. |
| `app_core/themes.py` | ~170 lines | Theme definitions as Pydantic models + one resolver. Validation is Pydantic. |
| `app_core/sweep.py` | ~30 lines | Wires the expiry sweep into APScheduler. |
| `src/navigation.ts` role → section map | ~50 lines | App-specific permission matrix |
| `src/components/sidebar.tsx`, `screen-shell.tsx` | ~150 lines each | Layout components |

No password hashing, token signing, validation or rate limiting is hand-written.

## Frontend added in M7
| Library | Version | License | Purpose |
|---|---|---|---|
| react-native-toast-message | 2.5.2 | MIT | Success / error toasts (iOS, Android, web); mounted once in `app/_layout.tsx` |
