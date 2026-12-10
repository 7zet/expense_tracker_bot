# expense_tracker

> Telegram bot + Mini App for tracking expenses and income — you almost never type an expense,
> the bot catches it from text, voice, screenshots and forwarded bank notifications, and you confirm with one tap.

**Status:** in development (Phase 0 — project scaffold).

## Stack

Python 3.12 · aiogram 3 · FastAPI · PostgreSQL 16 · SQLAlchemy 2 (async) · Alembic · Redis 7 · arq ·
Google Gemini · faster-whisper (local Uzbek STT) · Groq Whisper · React + Vite (Mini App) · Docker Compose · Caddy.

See [CLAUDE.md](CLAUDE.md) for the full product spec, architecture and decision log.

## Run locally

Requirements: Docker (with Compose v2), [uv](https://docs.astral.sh/uv/), GNU Make.

```bash
cp .env.example .env          # then set BOT_TOKEN (from @BotFather) and BOT_USERNAME
make up                       # builds images, runs migrations, starts the whole stack
make logs s=bot               # follow bot logs
```

- Bot: send `/ping` to your bot → `pong 🏓`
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

## License

MIT
