#!/usr/bin/env bash
# Run JobPilot locally with one command: Postgres, the FastAPI backend, the background worker and the
# React dashboard.
#
#   ./run.sh                    first run sets everything up, later runs just start
#   ./run.sh --skip-install     don't check Python/npm dependencies
#   ./run.sh --db docker        force a database: docker | external
#
# Ports: API_PORT (default 8000), WEB_PORT (default 3000). Ctrl+C stops everything.
#
# Database, picked in this order unless --db is given:
#   external  DATABASE_URL is set (environment or backend/.env)
#   docker    the Docker daemon is running (starts only the postgres service from docker-compose.yml)
# External databases need the pgvector extension available (Postgres.app includes it).
#
# Written for the bash 3.2 that ships with macOS (no `wait -n`, no associative arrays).

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"
VENV="${VENV:-$BACKEND/.venv}"
PY="$VENV/bin/python"
API_PORT="${API_PORT:-8000}"
WEB_PORT="${WEB_PORT:-3000}"
ENV_FILE="$BACKEND/.env"

SKIP_INSTALL=0
DB_MODE=""
while [ $# -gt 0 ]; do
  case "$1" in
    --skip-install) SKIP_INSTALL=1 ;;
    --db) DB_MODE="${2:-}"; shift ;;
    --db=*) DB_MODE="${1#--db=}" ;;
    -h|--help) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $1 (try --help)" >&2; exit 2 ;;
  esac
  shift
done

# ---------- output helpers ----------
if [ -t 1 ]; then BOLD=$'\033[1m'; BLUE=$'\033[34m'; YEL=$'\033[33m'; RED=$'\033[31m'; GRN=$'\033[32m'; MAG=$'\033[35m'; RST=$'\033[0m'
else BOLD=""; BLUE=""; YEL=""; RED=""; GRN=""; MAG=""; RST=""; fi
step() { printf '%s==>%s %s\n' "$BOLD$BLUE" "$RST" "$*"; }
warn() { printf '%swarning:%s %s\n' "$YEL" "$RST" "$*" >&2; }
die()  { printf '%serror:%s %s\n' "$RED" "$RST" "$*" >&2; exit 1; }
prefix() { awk -v p="$1" '{ print p $0; fflush() }'; }

# ---------- process management ----------
PIDS=()
descendants() { local c; for c in $(pgrep -P "$1" 2>/dev/null); do descendants "$c"; echo "$c"; done; }
stop_tree() {  # TERM a process and its descendants, wait up to 5s, then KILL
  local pid all="$1 $(descendants "$1")"
  # shellcheck disable=SC2086
  kill -TERM $all 2>/dev/null || true
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    local alive=0
    for pid in $all; do kill -0 "$pid" 2>/dev/null && alive=1; done
    [ "$alive" = 0 ] && return
    sleep 0.5
  done
  # shellcheck disable=SC2086
  kill -KILL $all 2>/dev/null || true
}
cleanup() {
  local code=$?
  trap - INT TERM EXIT
  if [ ${#PIDS[@]} -gt 0 ]; then
    echo; step "Stopping..."
    # Newest first: the reverse of the order they started in.
    local i
    for ((i = ${#PIDS[@]} - 1; i >= 0; i--)); do stop_tree "${PIDS[$i]}"; done
  fi
  [ "$DB_MODE" = docker ] && echo "Postgres keeps running in Docker. Stop it with: docker compose stop postgres"
  exit "$code"
}
trap cleanup INT TERM EXIT

port_free() { ! lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1; }

env_get() {  # read KEY from the environment, else from backend/.env
  local key="$1" val="${!1:-}"
  if [ -z "$val" ] && [ -f "$ENV_FILE" ]; then
    val="$(grep -E "^${key}=" "$ENV_FILE" | tail -1 | cut -d= -f2- || true)"
  fi
  printf '%s' "$val"
}

# ---------- prerequisites ----------
step "Checking prerequisites"
command -v python3 >/dev/null || die "python3 not found (need 3.11+)"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || die "Python 3.11+ required, found $(python3 -V)"
command -v node >/dev/null || die "node not found (need 24+)"
[ "$(node -p 'process.versions.node.split(".")[0]')" -ge 24 ] || die "Node 24+ required, found $(node -v)"
command -v npm >/dev/null || die "npm not found"
port_free "$API_PORT" || die "Port $API_PORT is in use. Set API_PORT=... or stop what's using it."
port_free "$WEB_PORT" || die "Port $WEB_PORT is in use. Set WEB_PORT=... or stop what's using it."

# ---------- dependencies ----------
if [ "$SKIP_INSTALL" = 0 ]; then
  if [ ! -x "$PY" ]; then
    step "Creating Python virtualenv in backend/.venv"
    python3 -m venv "$VENV"
  fi
  STAMP="$VENV/.jobpilot-installed"
  if [ ! -f "$STAMP" ] || [ "$BACKEND/pyproject.toml" -nt "$STAMP" ]; then
    step "Installing backend dependencies"
    "$PY" -m pip install -q --upgrade pip
    "$PY" -m pip install -q -e "$BACKEND[dev]"
    # Chromium for the platform sign-in window (and later, the agent). Already-installed is a no-op.
    "$PY" -m playwright install chromium \
      || warn "Couldn't install Chromium. Connect a platform by pasting a session file instead."
    touch "$STAMP"
  fi
  if [ ! -d "$FRONTEND/node_modules" ] || [ "$FRONTEND/package.json" -nt "$FRONTEND/node_modules/.package-lock.json" ]; then
    step "Installing frontend dependencies"
    (cd "$FRONTEND" && npm install --no-audit --no-fund)
  fi
fi
[ -x "$PY" ] || die "backend/.venv is missing; run without --skip-install"

# ---------- backend/.env ----------
if [ ! -f "$ENV_FILE" ]; then
  step "Creating backend/.env with fresh secrets"
  MASTER_KEY="$("$PY" -c 'import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
  JWT="$("$PY" -c 'import secrets;print(secrets.token_urlsafe(48))')"
  if [ -n "${ANTHROPIC_API_KEY:-}" ]; then PROVIDER=anthropic; else PROVIDER=fake; fi
  umask 077
  cat > "$ENV_FILE" <<EOF
# Local development settings (generated by run.sh). Keep this file private.
ENV=dev
JOBPILOT_MASTER_KEY=$MASTER_KEY
JWT_SECRET=$JWT
COOKIE_SECURE=false
STORAGE_BACKEND=local
STORAGE_LOCAL_ROOT=./data/storage
LOG_JSON=false
CORS_ORIGINS=["http://localhost:$WEB_PORT"]
# "fake" makes no AI calls. Resumes are still read by the offline reader (RESUME_READER).
LLM_PROVIDER=$PROVIDER
ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY:-}
# Career sites: OpenAI's web search finds companies' job pages. Without it that search is skipped.
OPENAI_API_KEY=${OPENAI_API_KEY:-}
# Your Postgres (needs pgvector). Leave unset to use Postgres in Docker instead.
# DATABASE_URL=postgresql+asyncpg://user:pass@localhost:5432/jobpilot
EOF
  umask 022
fi
if [ "$(env_get LLM_PROVIDER)" = fake ]; then
  warn "LLM_PROVIDER=fake: no AI calls are made. Resumes are read offline; add ANTHROPIC_API_KEY and set LLM_PROVIDER=anthropic in backend/.env for AI features."
fi

# ---------- database ----------
DATABASE_URL="$(env_get DATABASE_URL)"
if [ -z "$DB_MODE" ]; then
  if [ -n "$DATABASE_URL" ]; then DB_MODE=external
  elif command -v docker >/dev/null && docker info >/dev/null 2>&1; then DB_MODE=docker
  else die "No database configured. Set DATABASE_URL in backend/.env (a Postgres with pgvector), or start Docker."; fi
fi

case "$DB_MODE" in
  external)
    [ -n "$DATABASE_URL" ] || die "--db external needs DATABASE_URL (environment or backend/.env)"
    step "Using database from DATABASE_URL"
    ;;
  docker)
    step "Starting Postgres in Docker"
    # Compose requires these to be set even for one service.
    (cd "$ROOT" && JOBPILOT_MASTER_KEY="$(env_get JOBPILOT_MASTER_KEY)" JWT_SECRET="$(env_get JWT_SECRET)" \
      docker compose up -d postgres) || die "docker compose failed"
    for i in $(seq 1 60); do
      (cd "$ROOT" && docker compose exec -T postgres pg_isready -U jobpilot >/dev/null 2>&1) && break
      [ "$i" = 60 ] && die "Postgres container didn't become ready"
      sleep 1
    done
    DATABASE_URL="postgresql+asyncpg://jobpilot:${POSTGRES_PASSWORD:-jobpilot}@localhost:5432/jobpilot"
    ;;
  *) die "Unknown --db mode '$DB_MODE' (use docker or external)" ;;
esac
export DATABASE_URL

# ---------- migrations + seed ----------
step "Applying database migrations"
(cd "$BACKEND" && "$VENV/bin/alembic" upgrade head) || die "Migrations failed"
(cd "$BACKEND" && "$PY" -m app.cli seed >/dev/null) || die "Seeding failed"

# ---------- start API + web ----------
step "Starting API on :$API_PORT, worker, and dashboard on :$WEB_PORT"
# The time limit stops a reload from waiting forever on the dashboard's live (SSE) log stream.
(cd "$BACKEND" && exec "$VENV/bin/uvicorn" app.main:app --reload --timeout-graceful-shutdown 3 --port "$API_PORT") \
  > >(prefix "${MAG}[api] ${RST}") 2>&1 &
API_PID=$!
PIDS+=("$API_PID")

# The worker runs the agent (searches, scoring). watchfiles restarts it when backend code changes.
(cd "$BACKEND" && exec "$VENV/bin/watchfiles" --filter python "$PY -m app.worker" app) \
  > >(prefix "${YEL}[worker] ${RST}") 2>&1 &
PIDS+=("$!")

(cd "$FRONTEND" && API_INTERNAL_URL="http://localhost:$API_PORT" \
  exec npm run dev -- --port "$WEB_PORT") > >(prefix "${GRN}[web] ${RST}") 2>&1 &
WEB_PID=$!
PIDS+=("$WEB_PID")

for i in $(seq 1 90); do
  curl -sf "http://localhost:$API_PORT/api/health" >/dev/null 2>&1 && break
  kill -0 "$API_PID" 2>/dev/null || die "API exited during startup (see [api] output above)"
  [ "$i" = 90 ] && warn "API isn't answering /api/health yet; continuing"
  sleep 1
done

cat <<EOF

${BOLD}JobPilot is running${RST}
  Dashboard  http://localhost:$WEB_PORT
  API docs   http://localhost:$API_PORT/api/docs
  Database   $DB_MODE
Press Ctrl+C to stop.

EOF

# ---------- supervise: exit (and stop everything) if any process dies ----------
while :; do
  for pid in "${PIDS[@]}"; do
    if ! kill -0 "$pid" 2>/dev/null; then
      warn "A process exited unexpectedly (pid $pid); shutting down"
      exit 1
    fi
  done
  sleep 2
done
