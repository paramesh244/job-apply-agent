# JobPilot

JobPilot is a self-hosted, multi-user job-search agent. It finds fresh, low-competition jobs on Naukri,
LinkedIn and Indeed, scores them against your profile, writes a truthful tailored resume for each one, and
then applies, waits for your approval, or does a dry run. A web dashboard records every job with its
original link and the exact resume that was sent.

> **Read this first.** LinkedIn, Naukri and Indeed restrict automated access in their terms of service,
> and accounts using automation can be limited or suspended. JobPilot defaults to Review mode, uses
> conservative limits, never solves CAPTCHAs and never fabricates resume content. See
> [docs/compliance.md](docs/compliance.md).

## Status

| Phase | Scope | State |
|---|---|---|
| 1 | Foundations, auth, master profile, search profiles, answer bank, dashboard shell, audit log + live SSE | **Built** |
| 2 | Discovery (Naukri, LinkedIn, Indeed), dedupe, 24h / applicant filters, task queue + worker, scoring | **Built** |
| 3 | Tailored resumes with claim validation, PDF/DOCX, diffs | **Built** |
| 4 | Remote login viewer, Naukri apply flow, review queue, then LinkedIn / Indeed / external forms | Planned |
| 5 | Engine control, schedules, limits, notifications, Gmail, analytics, extras | Planned |

Design documents: [architecture](docs/architecture.md), [database schema](docs/erd.md),
[compliance](docs/compliance.md).

## Run locally with one command

```bash
./run.sh            # or: make run
```

On the first run it creates `backend/.venv`, installs Python and npm dependencies, writes
`backend/.env` with fresh secrets, starts a database, applies migrations, and then runs the API
(http://localhost:8000) and the dashboard (http://localhost:3000) together, with prefixed logs.
Ctrl+C stops everything. Later runs skip the steps that are already done.

The database is `DATABASE_URL` from `backend/.env` (any Postgres with the pgvector extension, for
example Postgres.app), otherwise Postgres in Docker if the Docker daemon is running. Force one with
`--db docker|external`. Without `ANTHROPIC_API_KEY` in your
environment on the first run, it starts in offline mode (`LLM_PROVIDER=fake`); add the key to
`backend/.env` later. Run `./run.sh --help` for all options.

## Quick start (Docker)

```bash
cp .env.example .env
make keys            # paste the two printed values into .env
# add ANTHROPIC_API_KEY to .env, or set LLM_PROVIDER=fake to run offline
make up              # builds and starts everything
open http://localhost:8080
```

`make up` starts Postgres (with pgvector), MinIO, a one-shot `migrate` job (Alembic + seed data), the
FastAPI API, the background worker, the React dashboard (static build), and Caddy as the single entry point on port 8080.

### Deploying to a VPS

1. Point a domain at the server, and in `deploy/Caddyfile` replace `:80` with the domain. Caddy then
   gets a TLS certificate automatically.
2. In `.env` set `PUBLIC_URL=https://your.domain`, `COOKIE_SECURE=true`, `HTTP_PORT=80`, and strong
   `POSTGRES_PASSWORD` / `MINIO_ROOT_PASSWORD` values.
3. Keep `.env` out of version control. Losing `JOBPILOT_MASTER_KEY` makes stored sessions unreadable.

## Local development

Requirements: Python 3.11+, Node 24+ (`nvm use` picks it up from `.nvmrc`). Postgres comes from Docker (`docker compose up -d postgres minio`) or
any Postgres 16 with pgvector.

```bash
make dev-setup       # backend/.venv + npm install
cp .env.example backend/.env   # then set DATABASE_URL=postgresql+asyncpg://jobpilot:jobpilot@localhost:5432/jobpilot
make dev-api         # migrates, then runs uvicorn on :8000
make dev-worker      # the agent: scheduled searches, job checks and scoring
make dev-web         # Vite dev server on :3000, proxying /api to :8000
```

API docs: http://localhost:8000/api/docs

## Tests

```bash
make test            # all backend tests
make test-unit       # unit tests only, no database needed
make test-web        # frontend typecheck + lint
```

Integration tests use `TEST_DATABASE_URL` when set. Otherwise they start an embedded Postgres with pgvector
through the `pgserver` package, so Docker isn't required. The schema is built by running the real Alembic
migrations. LLM calls use `FakeProvider`, so tests never hit the network or cost money.

## Configuration

All settings come from environment variables (see `backend/app/config.py` and `.env.example`).

| Variable | Default | Purpose |
|---|---|---|
| `JOBPILOT_MASTER_KEY` | required | 32-byte base64 key that wraps each user's data key |
| `JWT_SECRET` | required | Signs session tokens and local file links (32+ chars) |
| `DATABASE_URL` | local Postgres | `postgresql+asyncpg://...` |
| `ANTHROPIC_API_KEY` | none | Claude API key |
| `LLM_PROVIDER` | `anthropic` | `fake` for offline use |
| `LLM_MODEL_DEFAULT` | `claude-opus-5-5` | Model for every LLM task |
| `LLM_MODELS` | `{}` | Per-task overrides, e.g. `{"jd_extract": "claude-haiku-4-5"}` |
| `LLM_EFFORTS` | parse/extract/judge `low` | Per-task effort level |
| `RESUME_TAILOR` | `auto` | `ai` (Claude rewords, every claim is checked), `offline` (your bullets, reordered; free), or `auto` = AI when a key is set |
| `LLM_REFUSAL_FALLBACK` | `true` | Server-side fallback when a model declines (Claude API only) |
| `LLM_DEFAULT_MONTHLY_BUDGET_USD` | `25` | Per-user monthly cap; calls stop when reached |
| `STORAGE_BACKEND` | `local` | `local` or `s3` (MinIO/S3/R2) |
| `COOKIE_SECURE` | `true` | Set `false` only for plain-HTTP local use |
| `TRUST_PROXY_HEADERS` | `false` | Trust `X-Forwarded-For` (behind Caddy) |
| `RATE_LIMIT_AUTH_PER_MIN` / `RATE_LIMIT_DEFAULT_PER_MIN` | 10 / 240 | Per-IP API limits |

Every LLM call is recorded in `llm_calls` with tokens, cache usage, cost and latency. The dashboard shows
the month's spend in the top strip.

## Project layout

```
backend/   FastAPI app, SQLAlchemy models, Alembic migrations, services, tests
frontend/  React dashboard (Vite, React Router, TypeScript, Tailwind)
deploy/    Caddy reverse-proxy config
docs/      Architecture, schema, compliance
```

## Adding a platform connector

Connectors arrive in Phase 2. Each platform implements two small interfaces:

- `JobSource` (`backend/app/services/discovery/`): `search(query)` yields raw jobs, and `normalize(raw)`
  maps them to the common schema, including posting age and applicant count.
- `ApplyFlow` (`backend/app/services/apply/`): `can_handle(posting)` and `apply(...)`.

Page selectors live in `backend/app/selectors/<platform>.yaml`, so a site layout change is usually a
YAML edit. Full guide: `docs/adding-a-connector.md` (Phase 2).

## Troubleshooting

| Symptom | Fix |
|---|---|
| API exits with `JOBPILOT_MASTER_KEY is not set` | Run `make keys` and paste the values into `.env` |
| Login works but you are signed out on every request | Over plain HTTP, set `COOKIE_SECURE=false` |
| Resume upload returns 402 | The monthly LLM budget is used up; raise it in the `users` table |
| Resume upload returns 502 | Check `ANTHROPIC_API_KEY` and the API logs (secrets are redacted) |
| Resume PDF download returns 503 | Chromium is missing: run `backend/.venv/bin/python -m playwright install chromium`. The DOCX still works |
| Live log shows "Reconnecting" | The API must be reachable at `/api/events/stream`; behind another proxy, disable response buffering |
| macOS: `pip`/`venv` hangs, or `dlopen ... library load mig callout failed` | macOS can't verify newly installed native libraries. Check Activity Monitor for `syspolicyd` at high CPU, restart it with `sudo killall syspolicyd`, or reboot. Allow Terminal access to Documents if prompted. |
