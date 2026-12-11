# Expense Tracker with AI

> Telegram bot + Mini App for tracking expenses and income — you almost never type an expense,
> the bot catches it from text, voice, screenshots and forwarded bank notifications, and you confirm with one tap.

**Status:** in development (Phase 3 — text input → AI parser → confirmation card → save, reports,
CBU exchange rates with automatic conversion).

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

- Bot: `/start` (pick a language → personal space is created), `/spaces`, `/settings`,
  send `taksi 25k` → confirmation card → ✅ Save (↩️ Undo for 10 min), `/last`,
  `/today` `/week` `/month` (Uzbek aliases `/bugun` `/hafta` `/oy`), `/rates` (`/kurs`)
- AI parsing: set `GEMINI_API_KEY` (and optionally `GEMINI_MODEL`, default `gemini-3.5-flash-lite`).
  Without a key the bot still works: simple `<what> <amount>` messages are parsed locally, anything
  else gets a hint to use that format. `AI_FEATURES_ENABLED=false` switches the LLM off.
  **Note:** on the Gemini free tier Google may use submitted data to improve its products.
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

## How text input works

1. **Fast path** (`app/domain/amount_parser.py`) — a deterministic parser for `taksi 25k`,
   `obed 45 ming`, `kofe 3$`, `1.5 mln oylik`, `45 000`… No API call; returns nothing when unsure.
2. **LLM** (`app/ai`) — Gemini via the official `google-genai` SDK with a JSON response schema
   (amounts as decimal strings, never floats), timeouts, retries with backoff and a per-user
   Redis rate limit. The prompt is a versioned file (`app/ai/prompts/parse_text.v1.txt`).
3. **Post-validation** — amount > 0, allowed currency, space/category ids must belong to the user;
   anything else is dropped, never trusted. Several transactions → several cards.
4. **Draft → card → save** — nothing is saved without a tap. Foreign-currency records show
   `≈ 375 000 so'm` on the card and are converted on save (see below). Every save teaches
   `space_hints`.

## Exchange rates

- **Source of truth:** the Central Bank of Uzbekistan JSON API (`cbu.uz/uz/arkhiv-kursov-valyut/json/`,
  free, no key). Some currencies are quoted per 10 units (`Nominal`); rates are stored per 1 unit.
- **Fallback:** Frankfurter's mirror of the CBU rates
  (`api.frankfurter.dev/v2/providers/cbu/rates?base=USD&quotes=UZS`).
- **Lookup** of "rate of C on day D" (`app/services/fx`): Redis cache → `fx_rates` table → live
  sources (both answer with the last rate published on or before D, which covers weekends and
  holidays). If both sources are down the last known rate is used and flagged **stale** (⚠️ on
  cards and in `/kurs`); with no rate at all the record stays "rate pending".
- **Snapshot:** every record stores the original amount, the converted amount in the space's base
  currency, and the rate, rate date and source used. Cross rates (e.g. a EUR space) go through UZS.
- **Schedule:** `worker-jobs` fetches all rates at 00:05, 09:05, 13:05 and 18:05 Asia/Tashkent
  (and at startup), then backfills "rate pending" and stale records. After 3 failed runs in a row
  `ADMIN_TG_ID` gets one alert (and one "recovered" message later).
- A space's base currency can be changed in `/spaces` (owner/admin) while it has no records.

## Architecture (so far)

Layered, dependencies point inward: `bot → services → repositories → models`, with pure rules in
`app/domain` (money in minor units, role/permission matrix, enums). Handlers contain no SQL or
business logic; services check permissions and flush, and the bot's DB middleware owns the
transaction (commit on success, rollback on error).

## License

MIT
