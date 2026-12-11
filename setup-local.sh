#!/usr/bin/env bash
# One-time local setup. Run from the project root:   bash setup-local.sh
# Safe to run again: it will not overwrite your local .env files a second time.
# Flag --skip-install: only do the file clean-up and .env creation (no installs, no MongoDB check, no seed, no tests).
set -euo pipefail
cd "$(dirname "$0")"

SKIP_INSTALL=0
[ "${1:-}" = "--skip-install" ] && SKIP_INSTALL=1

say() { printf '\n== %s\n' "$*"; }
fail() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

# ---- 1. tools --------------------------------------------------------------
PY=$(command -v python3.11 || command -v python3.12 || command -v python3 || true)
[ -n "$PY" ] || fail "Python 3.11 or newer is missing. Install it with:  brew install python@3.11"

if [ "$SKIP_INSTALL" = 0 ]; then
  say "Checking tools"
  "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' \
    || fail "Python 3.11 or newer is required (found: $("$PY" --version)). Install it with:  brew install python@3.11"
  command -v node >/dev/null 2>&1 || fail "Node.js is missing. Install it with:  brew install node@20"
  node -e 'process.exit(Number(process.versions.node.split(".")[0]) >= 20 ? 0 : 1)' \
    || fail "Node 20 or newer is required (found: $(node --version))."
  command -v yarn >/dev/null 2>&1 || fail "Yarn 1 is missing. Install it with:  npm install -g yarn"
fi

# ---- 2. remove Emergent-only files ----------------------------------------
say "Removing Emergent-specific files"
rm -rf .emergent frontend/.metro-cache
rm -rf frontend/scripts/cmd-guard
rm -f frontend/scripts/cmd-guard.js frontend/scripts/install-guard.sh frontend/scripts/sync-shims.sh
if [ -f frontend/package.json ]; then
  "$PY" - <<'PY'
import json, pathlib
p = pathlib.Path("frontend/package.json")
d = json.loads(p.read_text())
if d.get("scripts", {}).pop("preinstall", None) is not None:  # Emergent's install guard; not needed locally
    p.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n")
    print("Removed the Emergent preinstall hook from frontend/package.json")
else:
    print("No preinstall hook found (already clean)")
PY
fi

# ---- 3. environment files with fresh secrets -------------------------------
say "Creating local .env files"
if [ -f backend/.env.local-ready ]; then
  echo "Already created earlier, keeping your current backend/.env and frontend/.env"
else
  for pair in "backend/.env:backend/.env.example" "frontend/.env:frontend/.env.example"; do
    target="${pair%%:*}"; example="${pair##*:}"
    [ -f "$example" ] || fail "$example is missing"
    if [ -f "$target" ]; then
      mv "$target" "$target.emergent.bak"
      echo "Moved the old $target to $target.emergent.bak (it holds the preview's settings: delete it when you are done)"
    fi
    cp "$example" "$target"
  done
  JWT=$("$PY" -c 'import secrets; print(secrets.token_hex(32))')
  HOOK=$("$PY" -c 'import secrets; print(secrets.token_hex(32))')
  "$PY" - "$JWT" "$HOOK" <<'PY'
import pathlib, re, sys
jwt, hook = sys.argv[1], sys.argv[2]
p = pathlib.Path("backend/.env")
s = p.read_text()
s = re.sub(r'^JWT_SECRET=.*$', lambda m: f'JWT_SECRET="{jwt}"', s, flags=re.M)
s = re.sub(r'^MOCK_UPI_WEBHOOK_SECRET=.*$', lambda m: f'MOCK_UPI_WEBHOOK_SECRET="{hook}"', s, flags=re.M)
p.write_text(s)
print("Generated fresh JWT_SECRET and MOCK_UPI_WEBHOOK_SECRET in backend/.env")
PY
  touch backend/.env.local-ready
fi

if [ "$SKIP_INSTALL" = 1 ]; then
  say "Done (clean-up and .env only). Run again without --skip-install to install and seed."
  exit 0
fi

# ---- 4. MongoDB must be running ---------------------------------------------
say "Checking MongoDB on localhost:27017"
if ! (exec 3<>/dev/tcp/127.0.0.1/27017) 2>/dev/null; then
  cat >&2 <<'MSG'

MongoDB is not running. Start it in ONE of these ways, then run this script again:
  1) Docker Desktop:   docker compose up -d mongo
  2) Homebrew:         brew tap mongodb/brew && brew install mongodb-community@7.0 && brew services start mongodb-community@7.0
MSG
  exit 1
fi

# ---- 5. install packages -----------------------------------------------------
say "Installing backend packages"
( cd backend
  "$PY" -m venv .venv
  .venv/bin/python -m pip install --quiet --upgrade pip
  .venv/bin/pip install --quiet -r requirements-dev.txt )

say "Installing frontend packages (a few minutes)"
( cd frontend && yarn install )

# ---- 6. demo data and a first test run ----------------------------------------
say "Seeding demo data (restaurants Spice Route and Pasta Lane)"
( cd backend && .venv/bin/python -m app_core.seed )

say "Running the backend tests once"
( cd backend && .venv/bin/pytest -q ) || echo "Some tests failed: copy the output and send it to me."

cat <<'MSG'

All set. Start the app:
  Terminal 1:  cd backend  && source .venv/bin/activate && uvicorn server:app --host 127.0.0.1 --port 8001 --reload
  Terminal 2:  cd frontend && yarn web           (opens http://localhost:8081)
or in VS Code: Terminal > Run Task > "Start everything".
MSG
