SHELL := /bin/bash
.DEFAULT_GOAL := help

PYTHON_SOURCES := packages apps/api apps/worker apps/mcp tests scripts

.PHONY: help install web-install web-check infra dev api worker mcp web migrate migrate-down migration-check revision seed demo-data demo-seed demo-reset demo-rebuild demo-snapshot demo-scenarios demo-rehearsal bench benchmark soak private-render private-validate agent-eval backup restore restore-drill upgrade-drill test lint fmt check schema smoke docker-up docker-down clean

help:
	@awk 'BEGIN {FS = ":.*##"; printf "ODP Core\n\n"} /^[a-zA-Z_-]+:.*?##/ {printf "  %-18s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

install: ## Install Python and web dependencies
	uv sync --extra dev
	npm --prefix apps/web install

web-install: ## Install web dependencies only
	npm --prefix apps/web install

web-check: ## Lint, typecheck, and build the web app
	npm --prefix apps/web run lint
	npm --prefix apps/web run typecheck
	npm --prefix apps/web run build

infra: ## Start local PostgreSQL, MinIO, MailHog
	docker compose up -d postgres minio mailhog

dev: ## Start api + worker + mcp + web locally
	./scripts/dev.sh

api: ## Start API with reload
	SERVICE_NAME=odp-api AUTH_MODE=dev uv run uvicorn odp_api.main:app --reload --host 127.0.0.1 --port 8000

worker: ## Start worker
	SERVICE_NAME=odp-worker uv run python -m odp_worker

mcp: ## Start MCP service shell
	SERVICE_NAME=odp-mcp uv run uvicorn odp_mcp.main:app --reload --host 127.0.0.1 --port 8001

web: ## Start Next.js
	npm --prefix apps/web run dev

migrate: ## Apply database migrations
	uv run alembic -c packages/db/alembic.ini upgrade head

migrate-down: ## Roll back all migrations
	uv run alembic -c packages/db/alembic.ini downgrade base

migration-check: ## Fail if models drift from migrations
	uv run alembic -c packages/db/alembic.ini check

revision: ## Create migration: make revision m="message"
	@test -n "$(m)" || (echo 'usage: make revision m="message"' && exit 1)
	uv run alembic -c packages/db/alembic.ini revision --autogenerate -m "$(m)"

seed: ## Seed demo tenant/project and publish ontology v1
	uv run python scripts/seed.py

demo-data: ## Generate deterministic ERP/MES/CRM/HRM demo CSV sources
	uv run python -m odp_db.demo_manufacturing --clean

demo-seed: demo-data ## Generate sources and import the manufacturing demo project
	uv run python scripts/demo_seed.py

demo-reset: ## Reset demo DB: truncate, then prefer fast snapshot restore (falls back to full rebuild when snapshot is absent/stale)
	uv run python scripts/demo_reset.py --yes

demo-rebuild: ## Full demo rebuild from generated sources (~9 min; required after migrations/generators change)
	uv run python scripts/demo_reset.py --mode rebuild --yes

demo-snapshot: ## Capture the current verified demo state as a pg_dump snapshot for fast resets
	uv run python scripts/demo_reset.py --snapshot-only --yes --json | tail -1

demo-scenarios: ## Run a demo failure scenario: args=sync-fail|sync-fix|writeback-fail|writeback-fix|approval-reject|status
	uv run python scripts/demo_scenarios.py $(args)

demo-rehearsal: ## D8 acceptance gate: 3 full rehearsal rounds (reset -> pages -> agent goldens -> SSE -> drills); services must be running
	uv run python scripts/demo_rehearsal.py

bench: ## Run the D5 100k-object performance baseline
	uv run python scripts/benchmark_d5.py

agent-eval: ## Run deterministic agent golden evaluations
	uv run python scripts/agent_eval.py

backup: ## Create a verified PostgreSQL backup into var/backups
	uv run python scripts/backup.py

restore: ## Restore a backup dump (usage: make restore FILE=var/backups/odp-...dump)
	@test -n "$(FILE)" || (echo 'usage: make restore FILE=<dump>' && exit 1)
	uv run python scripts/restore.py "$(FILE)"

restore-drill: ## Backup -> restore into ODP_DRILL_DATABASE_URL -> RPO/RTO report
	@test -n "$(ODP_DRILL_DATABASE_URL)" || (echo 'ODP_DRILL_DATABASE_URL must point to a scratch database' && exit 1)
	uv run python scripts/restore_drill.py

upgrade-drill: ## Migration down/up/rollback cycle in ODP_DRILL_DATABASE_URL
	@test -n "$(ODP_DRILL_DATABASE_URL)" || (echo 'ODP_DRILL_DATABASE_URL must point to a scratch database' && exit 1)
	uv run python scripts/upgrade_drill.py

benchmark: ## Capacity baseline: 100k-object list/search/facet p50/p95/max
	uv run python scripts/benchmark_d5.py $(ARGS)

soak: ## Soak baseline: sustained read mix, drift/error/memory gates
	uv run python scripts/soak_check.py $(ARGS)

test: ## Run Python tests
	uv run pytest

lint: ## Run Python lint and type checks
	uv run ruff check $(PYTHON_SOURCES)
	uv run mypy packages/core/odp_core packages/db/odp_db apps/api/odp_api apps/worker/odp_worker apps/mcp/odp_mcp packages/ops

fmt: ## Format Python code
	uv run ruff format $(PYTHON_SOURCES)
	uv run ruff check --fix $(PYTHON_SOURCES)

schema: ## Validate ontology schema examples
	uv run python schema/validate.py
	uv run python schema/validate.py schema/examples/discrete-manufacturing.pack.yaml --no-overlay

check: lint test schema ## Run all Python checks

smoke: ## Check local service health endpoints
	./scripts/smoke.sh

private-render: ## Render private-deployment Kubernetes manifests from deploy/private/values.yaml
	uv run python scripts/render_private_deployment.py

private-validate: ## Validate rendered private-deployment manifests
	uv run pytest -q tests/test_private_deployment.py

docker-up: ## Build and start the full Docker Compose stack
	docker compose up --build

docker-down: ## Stop the Docker Compose stack
	docker compose down

clean: ## Remove local build caches (keeps .venv and node_modules)
	rm -rf .pytest_cache .mypy_cache .ruff_cache coverage htmlcov
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
