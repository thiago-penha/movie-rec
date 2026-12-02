# Shortcuts for common commands. Recipes stick to commands that work the same in
# cmd, PowerShell and bash (docker, uv, npm), so this runs on Windows and in CI.
# Usage: make <target>   (e.g. make up, make test)

.PHONY: help install up down logs ps dev-fe test test-py test-fe lint fmt migrate migration seed eval eval-data

help:
	@echo "install  install Python (uv) and frontend (npm) dependencies"
	@echo "up       build and start db + services in the background"
	@echo "down     stop the stack (data in the db volume is kept)"
	@echo "logs     follow logs of all services"
	@echo "ps       show container status"
	@echo "dev-fe   start the frontend dev server on http://localhost:5173"
	@echo "test     run all tests (Python + frontend)"
	@echo "lint     run all linters"
	@echo "fmt      auto-format Python code"
	@echo "migrate  apply database migrations (also runs on every make up)"
	@echo "migration id=0002 m=\"add reviews\"  generate a migration from model changes"
	@echo "seed     fetch the TMDB catalog (make seed limit=200 for a quick sample)"
	@echo "eval     retrieval evaluation, writes docs/eval-results.md (first run ~1.5 h, then minutes)"
	@echo "eval-data  refetch the evaluation users from TMDB (lists, collections); changes the numbers"

install:
	uv sync --all-packages
	cd frontend && npm ci

up:
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f

ps:
	docker compose ps

dev-fe:
	cd frontend && npm run dev

test: test-py test-fe

test-py:
	uv run pytest

test-fe:
	cd frontend && npm test

lint:
	uv run ruff check .
	uv run ruff format --check .
	cd frontend && npm run lint

fmt:
	uv run ruff check --fix .
	uv run ruff format .

migrate:
	docker compose run --rm migrate

# Autogenerate runs in the migrate container (it has the right DATABASE_URL) and
# writes into db/migrations/versions/ through the bind mount. Read the file after:
# autogenerate misses things such as extensions.
migration:
	docker compose run --rm migrate alembic revision --autogenerate --rev-id $(id) -m "$(m)"
	uv run ruff format db
	uv run ruff check --fix db

# $(or ...): `make seed` fetches the full catalog, `make seed limit=200` a quick sample.
seed:
	docker compose run --rm ingestion python -m ingestion.cli seed --limit $(or $(limit),10000)

# The evaluation needs the embedding models (ingestion image) and the recommender's ranking
# code (mounted in, on PYTHONPATH): one container, no new service. Catalog vectors are
# cached in .eval-cache/ (git-ignored); the report goes to docs/eval-results.md.
# Absolute host paths ($(CURDIR)): Docker on Windows rejects relative ones in -v.
# MSYS_NO_PATHCONV: Git Bash would otherwise rewrite /app/... into a Windows path.
eval: export MSYS_NO_PATHCONV = 1
eval:
	docker compose run --rm -T -e PYTHONPATH=/app/services/recommender/src \
		-e EVAL_CACHE=/app/.eval-cache \
		-v "$(CURDIR)/services/recommender/src:/app/services/recommender/src" \
		-v "$(CURDIR)/docs:/app/docs" -v "$(CURDIR)/.eval-cache:/app/.eval-cache" \
		ingestion python -m recommender.evaluation

# Committed on purpose: every run uses the same users. Refetching changes them (and the numbers).
eval-data:
	docker compose run --rm -T ingestion python -m ingestion.cli eval-data \
		> services/recommender/src/recommender/evaluation/data/tmdb.json
