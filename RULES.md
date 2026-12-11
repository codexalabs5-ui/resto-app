# Standing rules

These apply to every task in this repo.

1. **Libraries over custom code.** Use a standard, well-maintained library for anything one already does. Never hand-write password hashing, token signing, validation, PDF/QR generation, rate limiting or date handling. Mention each new library in one line in the report and add it to DEPENDENCIES.md.
2. **Tenant isolation.** Every tenant-owned document has `tenant_id` and is accessed only through the tenant data-access layer (`app_core/repository.py`). Every new resource needs a test proving a Tenant A user cannot read or write Tenant B data.
3. **Money.** Prices and totals are calculated only on the server. Money is stored as integer paise. Never use floats.
4. **Interfaces and config.** Keep the `PaymentProvider` and `StorageProvider` interfaces. No platform-specific SDKs in app code. All config comes from env vars, and `.env.example` is kept up to date.
5. **Database rules.** These are enforced with unique indexes and covered by a test: one idempotency key per tenant, one open session per table, one live bill per session, and sequential order, ticket and bill numbers per tenant.
6. **Sessions.** Web uses the cookie session with CSRF, as already built. Mobile uses a bearer token.
7. **Simplicity.** Keep code readable and simple. Don't add features that weren't asked for.
8. **Save credits.**
   - After changes, run only the offline `pytest` suite (plus the new tests).
   - No testing agent or browser tests unless asked.
   - Don't re-run audits.
   - Don't re-verify earlier work.
9. **Reports are 15 lines at most.** Cover: what was built, how to try it, tests passed (counts), libraries added, deviations (also recorded in DEVIATIONS.md), known gaps. No marketing text, no preview boilerplate.
10. **Scope.** Follow the requirement IDs and test case IDs from the project documents. Stop after each task and wait for "next".
