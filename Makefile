# JobPilot developer commands. The project path may contain spaces, so paths are quoted.
SHELL := /bin/bash
PY ?= python3
VENV ?= backend/.venv
BIN := $(VENV)/bin

.PHONY: help run keys up down logs migrate seed dev-setup dev-api dev-worker dev-web test test-unit test-web lint fmt revision

help:
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-12s %s\n", $$1, $$2}'

run: ## Run DB + API + dashboard locally in one terminal (see run.sh)
	./run.sh

keys: ## Print fresh secrets for .env
	@cd backend && $(PY) -c "import base64,os,secrets;print('JOBPILOT_MASTER_KEY='+base64.urlsafe_b64encode(os.urandom(32)).decode());print('JWT_SECRET='+secrets.token_urlsafe(48))"

up: ## Build and start the whole stack (http://localhost:8080)
	docker compose up -d --build

down: ## Stop the stack
	docker compose down

logs: ## Tail logs
	docker compose logs -f --tail=100

migrate: ## Apply DB migrations (Docker)
	docker compose run --rm migrate

# ---------- local development without Docker for the app processes ----------
dev-setup: ## Create backend venv + install deps, install frontend deps
	$(PY) -m venv "$(VENV)"
	"$(BIN)/pip" install -e "backend[dev]"
	cd frontend && npm install

dev-api: ## Run the API with reload (needs Postgres; DATABASE_URL in backend/.env)
	cd backend && "../$(BIN)/alembic" upgrade head && "../$(BIN)/uvicorn" app.main:app --reload --timeout-graceful-shutdown 3 --port 8000

dev-worker: ## Run the background worker (the agent's searches and scoring), restarting on code changes
	cd backend && "../$(BIN)/watchfiles" --filter python "../$(BIN)/python -m app.worker" app

dev-web: ## Run the Next.js dev server (proxies /api to :8000)
	cd frontend && npm run dev

test: ## Backend tests (embedded Postgres, or TEST_DATABASE_URL)
	cd backend && "../$(BIN)/pytest" -q

test-unit: ## Backend unit tests only (no database)
	cd backend && "../$(BIN)/pytest" -q tests/unit

test-web: ## Frontend typecheck + lint
	cd frontend && npm run typecheck && npm run lint

lint: ## Ruff + mypy
	cd backend && "../$(BIN)/ruff" check app tests && "../$(BIN)/mypy" app

fmt: ## Auto-format backend
	cd backend && "../$(BIN)/ruff" check --fix app tests && "../$(BIN)/ruff" format app tests

revision: ## New Alembic migration: make revision m="message"
	cd backend && "../$(BIN)/alembic" revision --autogenerate -m "$(m)"
