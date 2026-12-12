#!/usr/bin/env bash
# Run Sprinto Growth OS on your own computer with one command:
#
#   ./scripts/run-local.sh
#
# It starts Postgres and Redis in Docker (unless they are already running on 5432/6379), installs the backend and
# frontend, writes backend/.env with freshly generated keys (only if it does not exist), applies migrations, and
# starts the API, the background worker, the scheduler and the web app. Press Ctrl+C to stop everything.
# The app starts empty: no sample data is created. Open http://localhost:3000 and register; the first account owns
# the workspace.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOGS="$ROOT/.local-logs"
mkdir -p "$LOGS"
say() { printf '\033[1;33m==>\033[0m %s\n' "$*"; }
fail() { printf '\033[1;31mError:\033[0m %s\n' "$*" >&2; exit 1; }
port_open() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

# ---------------------------------------------------------------- prerequisites
PY=""
for c in python3.13 python3.12 python3; do
  if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then PY="$c"; break; fi
done
[ -n "$PY" ] || fail "Python 3.12 or newer is needed (https://www.python.org/downloads/)."
command -v node >/dev/null || fail "Node.js 22 or newer is needed (https://nodejs.org/)."
node -e 'process.exit(parseInt(process.versions.node) < 20 ? 1 : 0)' || fail "Node.js 20+ is needed (22 recommended)."

# ---------------------------------------------------------------- Postgres and Redis
if port_open 5432; then
  say "Postgres is already running on port 5432 — using it."
else
  command -v docker >/dev/null || fail "Postgres is not running and Docker is not installed. Install Docker Desktop, or start Postgres 16 on port 5432."
  say "Starting Postgres in Docker (container sgos-db)…"
  docker start sgos-db >/dev/null 2>&1 || docker run -d --name sgos-db -e POSTGRES_USER=sgos -e POSTGRES_PASSWORD=sgos \
    -e POSTGRES_DB=sgos -p 5432:5432 -v sgos-pgdata:/var/lib/postgresql/data postgres:16 >/dev/null
  for _ in $(seq 1 30); do port_open 5432 && break; sleep 1; done
  sleep 2
fi
if port_open 6379; then
  say "Redis is already running on port 6379 — using it."
else
  command -v docker >/dev/null || fail "Redis is not running and Docker is not installed. Install Docker Desktop, or start Redis on port 6379."
  say "Starting Redis in Docker (container sgos-redis)…"
  docker start sgos-redis >/dev/null 2>&1 || docker run -d --name sgos-redis -p 6379:6379 redis:7-alpine >/dev/null
  for _ in $(seq 1 15); do port_open 6379 && break; sleep 1; done
fi

# ---------------------------------------------------------------- backend
cd "$ROOT/backend"
if [ ! -x .venv/bin/python ]; then
  say "Creating the Python environment…"
  "$PY" -m venv .venv
fi
say "Installing backend dependencies (first run takes a minute)…"
.venv/bin/pip install -q --upgrade pip >/dev/null
.venv/bin/pip install -q -e ".[dev]" >"$LOGS/pip.log" 2>&1 || { tail -20 "$LOGS/pip.log"; fail "Installing backend dependencies failed (see above)."; }

if [ ! -f .env ]; then
  say "Writing backend/.env with new secret keys…"
  SECRET=$(.venv/bin/python -c "import secrets;print(secrets.token_urlsafe(48))")
  FERNET=$(.venv/bin/python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())")
  cat > .env <<EOF
APP_ENV=development
DATABASE_URL=postgresql+psycopg://sgos:sgos@localhost:5432/sgos
REDIS_URL=redis://localhost:6379/0
APP_SECRET_KEY=$SECRET
APP_ENCRYPTION_KEY=$FERNET
COOKIE_SECURE=false
APP_PUBLIC_URL=http://localhost:3000
EOF
fi

say "Applying database migrations…"
.venv/bin/alembic upgrade head >"$LOGS/migrate.log" 2>&1 || { cat "$LOGS/migrate.log"; fail "Migrations failed (see above). Check DATABASE_URL in backend/.env."; }

# ---------------------------------------------------------------- frontend
cd "$ROOT/frontend"
if [ ! -d node_modules ]; then
  say "Installing frontend dependencies (first run takes a minute)…"
  npm install --silent --no-audit --no-fund
fi

# ---------------------------------------------------------------- start everything
PIDS=()
cleanup() {
  echo
  say "Stopping…"
  trap - INT TERM EXIT
  kill_tree() { local c; for c in $(pgrep -P "$1" 2>/dev/null); do kill_tree "$c"; done; kill "$1" 2>/dev/null || true; }
  for p in "${PIDS[@]}"; do kill_tree "$p"; done
  wait 2>/dev/null || true
  say "Stopped. Postgres and Redis keep running in Docker (docker stop sgos-db sgos-redis to stop them)."
}
trap cleanup INT TERM EXIT

cd "$ROOT/backend"
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 >"$LOGS/api.log" 2>&1 & PIDS+=($!)
.venv/bin/celery -A app.jobs worker --loglevel=INFO --concurrency=2 >"$LOGS/worker.log" 2>&1 & PIDS+=($!)
.venv/bin/celery -A app.jobs beat --loglevel=INFO --schedule "$LOGS/celerybeat-schedule" >"$LOGS/beat.log" 2>&1 & PIDS+=($!)
cd "$ROOT/frontend"
npx next dev -p 3000 >"$LOGS/web.log" 2>&1 & PIDS+=($!)

say "Waiting for the app to start…"
for _ in $(seq 1 60); do
  if curl -fs http://127.0.0.1:3000/api/health >/dev/null 2>&1; then break; fi
  sleep 1
done
curl -fs http://127.0.0.1:3000/api/health >/dev/null 2>&1 || { tail -20 "$LOGS/api.log" "$LOGS/web.log"; fail "The app did not start (logs above, all logs in .local-logs/)."; }

say "Sprinto Growth OS is running:  http://localhost:3000"
say "Logs are in .local-logs/. Press Ctrl+C to stop."
if command -v open >/dev/null; then open http://localhost:3000; elif command -v xdg-open >/dev/null; then xdg-open http://localhost:3000 >/dev/null 2>&1 || true; fi
wait
