# Local development helpers. `make help` lists targets.
COMPOSE ?= docker compose -f docker-compose.yml -f docker-compose.dev.yml
UV ?= uv run
m ?= change

.DEFAULT_GOAL := help
.PHONY: help up up-prod down logs ps migrate makemigration services lint format typecheck test test-cov shell psql

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2}'

up: ## Start the whole stack (dev overrides, hot reload)
	$(COMPOSE) up -d --build

up-prod: ## Start the stack without dev overrides
	docker compose up -d --build

down: ## Stop the stack
	$(COMPOSE) down

logs: ## Follow logs (s=service to filter)
	$(COMPOSE) logs -f --tail=100 $(s)

ps: ## Show containers
	$(COMPOSE) ps

migrate: ## Apply migrations
	$(COMPOSE) run --rm migrate alembic upgrade head

makemigration: ## Autogenerate a migration: make makemigration m="add users"
	$(COMPOSE) run --rm -v ./alembic:/app/alembic migrate alembic revision --autogenerate -m "$(m)"

services: ## Start only postgres + redis (for running tests on the host)
	$(COMPOSE) up -d --wait postgres redis

lint: ## Ruff lint + format check
	$(UV) ruff check .
	$(UV) ruff format --check .

format: ## Auto-format and fix lint
	$(UV) ruff format .
	$(UV) ruff check --fix .

typecheck: ## mypy
	$(UV) mypy app tests

test: ## Run tests (integration tests need `make services`)
	$(UV) pytest

test-cov: ## Tests with coverage report
	$(UV) pytest --cov --cov-report=term-missing

shell: ## Python shell inside the bot container
	$(COMPOSE) exec bot python

psql: ## psql inside the postgres container
	$(COMPOSE) exec postgres psql -U $${POSTGRES_USER:-expense_tracker} $${POSTGRES_DB:-expense_tracker}
