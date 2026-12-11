# Running the project on your own computer

## What you need (macOS)
- Node 20+ and Yarn 1:   `brew install node@20` then `npm install -g yarn`
- Python 3.11+:           `brew install python@3.11`
- MongoDB 6+:             either `docker compose up -d mongo` (needs Docker Desktop) or
                          `brew tap mongodb/brew && brew install mongodb-community@7.0 && brew services start mongodb-community@7.0`
- VS Code with the extensions it suggests when you open the folder, and Git.

## First time
1. Unzip your project and the dev kit into one folder, so `setup-local.sh` sits next to `backend/` and `frontend/`. Open the folder in VS Code.
2. In the VS Code terminal: `bash setup-local.sh`
   It removes Emergent-only files, creates fresh `.env` files with new secrets, installs everything, seeds demo data and runs the backend tests once.
3. Start the app: Terminal > Run Task > **Start everything**. The browser opens at http://localhost:8081.

## Demo logins (development only)
Restaurant code `spice-route` or `pasta-lane`; password by role: Owner123!, Admin123!, Billing123!, Counter123!.
Emails: `owner@spice-route.example.com`, `billing@spice-route.example.com`, `counter1@spice-route.example.com`, and so on.
Customer table links are printed by the seed: Terminal > Run Task > **Backend: seed demo data**.

## Everyday tasks (Terminal > Run Task)
- **Backend: tests**: the offline suite, needs only MongoDB running.
- **Frontend: lint + typecheck**.
- Debug the API: Run and Debug panel > "Debug API".

## Applying a patch I send you
```bash
git status                       # must be clean: commit or stash first
git apply --check the.patch      # dry run: prints nothing if it fits
git apply the.patch
```
Then run **Backend: tests**, and commit. If `--check` complains, send me the message and the file it names.

## Git and GitHub
```bash
git init && git add . && git commit -m "Local baseline"
```
Create a PRIVATE repository on GitHub and push to it. The `.gitignore` already excludes every `.env` file. Before the first push run:
`git ls-files | grep -E "(^|/)\.env($|\.)" | grep -v example` and confirm it prints nothing.

## Clean up the leftovers when ready
Delete `backend/.env.emergent.bak` and `frontend/.env.emergent.bak` (they hold the preview's settings), and decide whether to keep `memory/`, `test_reports/`, `TEMPLATE.md`, `test_result.md` and `design_guidelines.json` (all produced by the Emergent agent; none is needed to run the app).
Also change the app identifiers `com.emergent.tablesideqr...` in `frontend/app.json` to your own before building phone apps.

## Troubleshooting
- **Port in use:** `lsof -i :8001` (or `:8081`), then stop that process.
- **"Missing ... in .env" on backend start:** copy the missing line from `backend/.env.example`.
- **Login works but the page logs you out (Safari):** use Chrome for development; Safari rejects Secure cookies on plain http.
- **CORS error in the browser console:** `CORS_ORIGINS` in `backend/.env` must be exactly `http://localhost:8081`.
- **Testing on a phone:** location and cookies need HTTPS, so use a tunnel (for example `cloudflared tunnel --url http://localhost:8081`) and add its address to `CORS_ORIGINS` and `PUBLIC_WEB_URL`.
