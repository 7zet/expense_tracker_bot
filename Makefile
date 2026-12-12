# Local development helpers. `make help` lists targets.
COMPOSE ?= docker compose -f docker-compose.yml -f docker-compose.dev.yml
UV ?= uv run
m ?= change
LOCALES := app/bot/locales
POT := $(LOCALES)/messages.pot
# `_` / `gettext` are default keywords; `__` = lazy_gettext, `N_` = mark-only (app/bot/i18n.py).
BABEL_KEYWORDS := -k __ -k N_

.DEFAULT_GOAL := help
.PHONY: help up up-prod down logs ps migrate makemigration services lint format typecheck test test-cov test-stt shell psql i18n-extract i18n-update i18n-compile i18n-check i18n stt-models stt-benchmark webapp-install webapp-dev webapp-build webapp-lint webapp-test webapp-init-data audit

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

test-stt: ## Real-model STT tests (after `make stt-models`), inside the stt-tools image
	$(COMPOSE) --profile tools run --rm -v ./tests:/app/tests:ro \
		-v ./pyproject.toml:/app/pyproject.toml:ro stt-tools \
		python -m pytest -m stt -p no:cacheprovider tests/stt

stt-models: ## Download + convert the Uzbek STT models into the stt_models volume (args="--only primary")
	$(COMPOSE) --profile tools build stt-tools
	$(COMPOSE) --profile tools run --rm stt-tools python scripts/convert_stt_models.py $(args)
	$(COMPOSE) restart worker-stt

stt-benchmark: ## STT WER/CER + latency on data/stt_eval (args="--sweep -0.4,-0.6,-0.8")
	$(COMPOSE) --profile tools run --rm stt-tools python scripts/benchmark_stt.py $(args)

shell: ## Python shell inside the bot container
	$(COMPOSE) exec bot python

psql: ## psql inside the postgres container
	$(COMPOSE) exec postgres psql -U $${POSTGRES_USER:-expense_tracker} $${POSTGRES_DB:-expense_tracker}

audit: ## Known vulnerabilities in the Python and npm dependencies (needs network)
	uv export --frozen --no-dev --no-hashes --no-emit-project -q -o .audit-requirements.txt
	uvx pip-audit -r .audit-requirements.txt --no-deps --disable-pip; s=$$?; rm -f .audit-requirements.txt; exit $$s
	$(WEBAPP) npm audit

i18n-extract: ## Extract gettext messages from app/ into the .pot template
	$(UV) pybabel extract -F babel.cfg $(BABEL_KEYWORDS) --no-location --sort-output \
		--project="expense-tracker-ai" --copyright-holder="" --msgid-bugs-address="" -o $(POT) app

i18n-update: ## Merge the .pot template into the uz/en .po catalogs
	$(UV) pybabel update -i $(POT) -d $(LOCALES) -D messages --no-fuzzy-matching --ignore-obsolete

i18n-compile: ## Compile .po -> .mo (optional: the bot compiles .po in memory at startup)
	$(UV) pybabel compile -d $(LOCALES) -D messages --statistics

i18n-check: ## Fail if the .po catalogs are out of date with the template
	$(UV) pybabel update -i $(POT) -d $(LOCALES) -D messages --no-fuzzy-matching --ignore-obsolete --ignore-pot-creation-date --check

i18n: i18n-extract i18n-update ## Extract + update catalogs (then translate the new entries)

WEBAPP := cd webapp &&

webapp-install: ## Install Mini App dependencies (npm ci)
	$(WEBAPP) npm ci --no-audit --no-fund

webapp-dev: ## Mini App dev server on :5173 (proxies /api to :8100; see README)
	$(WEBAPP) npm run dev

webapp-build: ## Production build of the Mini App into webapp/dist
	$(WEBAPP) npm run build

webapp-lint: ## ESLint + TypeScript typecheck of the Mini App
	$(WEBAPP) npm run lint
	$(WEBAPP) npm run typecheck

webapp-test: ## Vitest (formatting helpers, API client validation)
	$(WEBAPP) npm test

webapp-init-data: ## Signed mock initData for local Vite dev: make webapp-init-data tg=<telegram id>
	@test -n "$(tg)" || (echo 'usage: make webapp-init-data tg=<telegram user id>' && exit 2)
	@echo "VITE_DEV_INIT_DATA=$$($(UV) python scripts/dev_init_data.py --tg-id $(tg))" > webapp/.env.local
	@echo "wrote webapp/.env.local (valid for WEBAPP_AUTH_MAX_AGE_SEC)"
