# Expense Tracker with AI

> Telegram bot + Mini App for tracking expenses and income — you almost never type an expense,
> the bot catches it from text, voice, screenshots and forwarded bank notifications, and you confirm with one tap.

**Status:** in development (Phase 1 — users, onboarding, spaces, categories, i18n).

## Stack

Python 3.12 · aiogram 3 · FastAPI · PostgreSQL 16 · SQLAlchemy 2 (async) · Alembic · Redis 7 · arq ·
Google Gemini · faster-whisper (local Uzbek STT) · Groq Whisper · React + Vite (Mini App) · Docker Compose · Caddy.

See `docs/` (coming in later phases) for architecture and design decisions.

## Run locally

Requirements: Docker (with Compose v2), [uv](https://docs.astral.sh/uv/), GNU Make.

```bash
cp .env.example .env          # then set BOT_TOKEN (from @BotFather) and BOT_USERNAME
make up                       # builds images, runs migrations, starts the whole stack
make logs s=bot               # follow bot logs
```

- Bot: `/start` (pick a language → personal space is created), `/spaces`, `/settings`
- API: <http://localhost:8100/health> (direct) or <https://localhost:8543/health> (through Caddy)

## Development

```bash
uv sync                       # install deps (+ dev group) into .venv
uv run pre-commit install     # git hooks: ruff + mypy
make services                 # postgres + redis only (for integration tests)
make lint typecheck test
make makemigration m="add users" && make migrate
```

`make help` lists all targets.

### Translations (uz / en)

User-facing texts go through gettext (`aiogram.utils.i18n`); English source strings are msgids.
Catalogs live in `app/bot/locales/{uz,en}/LC_MESSAGES/messages.po` and are compiled **in memory**
when the bot starts, so there are no `.mo` build artefacts to keep in sync.

```bash
make i18n                     # extract strings from app/ and merge them into both .po files
# ...translate the new (empty) entries in uz and en...
make i18n-check               # catalogs in sync with the template?
```

`tests/unit/test_i18n.py` fails if any string is missing, untranslated, fuzzy or obsolete in
either locale, if placeholders/HTML tags differ, or if `messages.pot` is stale.

## Architecture (so far)

Layered, dependencies point inward: `bot → services → repositories → models`, with pure rules in
`app/domain` (money in minor units, role/permission matrix, enums). Handlers contain no SQL or
business logic; services check permissions and flush, and the bot's DB middleware owns the
transaction (commit on success, rollback on error).

## License

MIT
