# Release checklist: must be done before real use

Everything here works for the pilot/demo, but each item must be resolved before real customers or real money touch the system. References point to DEVIATIONS.md.

## Security
- [ ] **Set the production web address for CORS (D-12).** The API now only accepts browser requests from the addresses listed in `CORS_ORIGINS`. In production, set it to the real dashboard URL only (remove the preview and localhost entries), and keep `COOKIE_SECURE="true"`.
- [x] **Demo account buttons never ship (D-11).** They show only when `__DEV__` (false in every production build) AND `EXPO_PUBLIC_SHOW_DEMO_ACCOUNTS=true`. The demo seed refuses to run when `APP_ENV=production`; don't copy development databases (with seed users) into production.
- [ ] **Production startup guard (D-50).** Set `APP_ENV="production"`. The backend then refuses to start if `PAYMENT_PROVIDER="mock_upi"`, if `MOCK_UPI_DEV_PAGE="true"`, or if `JWT_SECRET` / the webhook secret is a placeholder (shorter than 32 characters, or containing change_me / placeholder / secret / example). Covered by `tests/test_m7_fixes.py`. A real UPI provider must be implemented behind `PaymentProvider` before taking online payments in production.
- [x] **Web login tokens are in secure cookies (D-13).** The web version keeps the session in an `HttpOnly; Secure; SameSite=Strict` cookie that page scripts can't read, and every change is CSRF-protected. Phones keep using the device keychain. Logout revokes the session on the server (D-16).
- [ ] **Serve the dashboard and API on the same site (D-13).** For example, `dashboard.example.com` and `api.example.com`, or a single domain. With different sites the strict cookie isn't sent and web login will fail.
- [ ] **Check the session cookie on the production domain (D-17).** In the preview, the backend sends `SameSite=strict` but the hosting proxy rewrites it to `SameSite=None; Partitioned`. CSRF protection doesn't depend on SameSite: every cookie write must carry an `X-CSRF-Token` that matches a secret signed into the session, and CORS only answers the listed origins, so cross-site writes are still rejected (403). But SameSite=None removes a second layer of defence, and the browser will send the cookie on cross-site requests such as GET links and embeds. Run these checks after every production deploy:
  1. **Cookie flags.** `curl -si -X POST https://<prod-domain>/api/auth/login -H 'Content-Type: application/json' -d '{"email":"…","password":"…","tenant_slug":"…","mode":"cookie"}' | grep -i set-cookie` must show `HttpOnly`, `Secure`, `SameSite=strict`, `Path=/api` and `Max-Age=28800`. If it shows `SameSite=None`, turn off the cookie rewrite on the proxy/CDN, or move to a host that doesn't rewrite it.
  2. **Browser view.** In browser DevTools → Application → Cookies, `re_session` shows HttpOnly ✓, Secure ✓, SameSite **Strict**. `document.cookie` must not contain `re_session`.
  3. **Same-site setup.** The dashboard origin and the API origin are the same site (the same registrable domain, e.g. `dashboard.example.com` + `api.example.com`, or one domain with `/api`). If they are cross-site, the Strict cookie is not sent and web login fails, which is the correct outcome; do not "fix" it by switching to SameSite=None.
  4. **CORS.** `CORS_ORIGINS` contains only the production dashboard origin (no `*`, no localhost, no preview URL). A preflight from another origin returns no `Access-Control-Allow-Origin`.
  5. **HTTPS.** `curl -sI http://<prod-domain>/` redirects to HTTPS, the certificate is valid, and HSTS is enabled. The `Secure` cookie is never sent over plain HTTP.
  6. **CSRF.** A cookie-authenticated `POST /api/users` without `X-CSRF-Token` returns 403, and one with a wrong token returns 403.
- [ ] **Regenerate the token-signing secret for production.** The `JWT_SECRET` in the preview's `backend/.env` is a development value and must NOT be reused. Generate a fresh one for each environment (`openssl rand -hex 32`) and store it only in the deployment's secret store (Publish → Secrets), never in a file in the repo. Changing it logs all staff out, which is expected.
- [x] **Keep `.env` files out of the repo.** `.gitignore` now excludes every `.env` / `.env.*` file except the `.env.example` templates, and no `.env` was ever committed (checked git history). Before each export, re-run the secret scan described in README "Secrets".
- [ ] **Share the login rate limit across servers (D-08).** The "10 login attempts per minute" limit is kept in each server's memory. With more than one server, or after a restart, attackers get extra tries. Point slowapi at Redis.
- [ ] **HTTPS everywhere (NFR-05).** Confirm the production domain only serves HTTPS and redirects HTTP.
- [ ] **Change seeded passwords / force reset on first login.** No real account should use a seed password.
- [ ] **Password reset (USR-05).** Staff currently need an owner to recreate their account if they forget a password.

## Reliability and operations
- [ ] **One expiry sweep per deployment (D-51).** The APScheduler job runs in every backend process (`EXPIRY_SWEEP_SECONDS`, default 30). That's safe (all updates are compare-and-set), but with several instances, consider running it in one worker only.
- [ ] **Pin every backend package version, not just the direct ones (D-15).** Generate a lock file (`pip-compile`) so every deploy installs identical versions.
- [ ] **Review the remaining frontend audit warnings (D-14).** 9 high + 1 moderate advisories sit inside Expo's build tools with no fix available yet. Re-run `yarn audit` on every Expo upgrade.
- [ ] **Daily database backups with a tested restore (NFR-07).**
- [ ] **Error tracking, structured logs and uptime alerts (NFR-09).**
- [ ] **Limit the database user's permissions.** Production MongoDB should use a dedicated user with access only to this app's database, reachable only from the backend's network.

## Product polish
- [ ] **Use the brand font (D-09).** The app currently uses the phone's system font. Bundle Plus Jakarta Sans (or the tenant's chosen font) with `expo-font`.
- [ ] **Phone-number login (D-05).** The spec allows email or phone; only email works today.
- [ ] **User management screen.** Owners can only add or deactivate staff through the API today; a screen is planned.

## Before each release
- [ ] `pytest` (offline) and `pytest -m integration` (against staging) both pass.
- [ ] `pip-audit -r backend/requirements.txt` shows no high/critical findings.
- [ ] `yarn audit` reviewed; any new high/critical finding is fixed or recorded in DEVIATIONS.md.
