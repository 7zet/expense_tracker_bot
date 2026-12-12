# Expense Tracker with AI

> Telegram bot + Mini App for tracking expenses and income — you almost never type an expense,
> the bot catches it from text, voice, screenshots and forwarded bank notifications, and you confirm with one tap.

**Status:** in development (Phase 7 — text, photo, voice and forwarded bank notification input →
AI parser → confirmation card → save, shared spaces with invites, reports, CBU exchange rates with
automatic conversion; local Uzbek speech-to-text cascade + Groq for English).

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
  `/today` `/week` `/month` (Uzbek aliases `/bugun` `/hafta` `/oy`), `/rates` (`/kurs`), `/privacy`,
  `/budget` (`/byudjet`), `/recurring` (`/takroriy`), `/export` (`/eksport`), `/delete_me`,
  `/dashboard` (`/panel`, the Mini App — see [Mini App](#mini-app-dashboard));
  send a payment screenshot or a receipt photo (needs `GEMINI_API_KEY`); send a voice message or
  a video note (Uzbek: `make stt-models` once; English: `GROQ_API_KEY`); forward card
  notifications from a bank bot (`/howto_forward`)
- AI parsing: set `GEMINI_API_KEY` (and optionally `GEMINI_MODEL`, default `gemini-3.5-flash-lite`).
  Without a key the bot still works: simple `<what> <amount>` messages are parsed locally, anything
  else (and every photo) gets a hint to use that format. `AI_FEATURES_ENABLED=false` switches the
  LLM off. **Note:** on the Gemini free tier Google may use submitted data to improve its products
  (see [Privacy](#privacy)).
- Voice: see [How voice works](#how-voice-works). Without models and without a Groq key the
  STT worker still starts and the bot answers voice messages with a polite "type it instead".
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
   Redis rate limit. The prompt is a versioned file (`app/ai/prompts/parse_text.v2.txt`).
3. **Post-validation** — amount > 0, allowed currency, space/category ids must belong to the user;
   anything else is dropped, never trusted. Several transactions → several cards.
4. **Draft → card → save** — nothing is saved without a tap. Foreign-currency records show
   `≈ 375 000 so'm` on the card and are converted on save (see below). Every save teaches
   `space_hints`.

## How photos work

Payment app screenshots (Click, Payme, Uzum, bank apps), card transfer receipts and photos of
paper receipts — sent as a photo or as a JPEG / PNG / WebP file (up to `IMAGE_MAX_MB`, default 10).

1. The largest photo size is downloaded **into memory** (no file on disk); the type is checked by
   its magic bytes, not by the file name.
2. Gemini vision reads it with `app/ai/prompts/parse_image.v1.txt` and a JSON schema
   (`is_payment`, transactions, optional receipt line items). The caption, if any, is extra
   context — `uy uchun` picks that space, exactly like in text.
3. The same post-validation, space suggestion, draft and confirmation card as text. Receipt items
   are shown collapsed (`🧾 Items on the receipt: 5`, tap to expand). Not a payment → a friendly
   hint. Photos share the per-user LLM rate limit with text.
4. The image is dropped right after the call; only the caption and the extracted JSON are kept
   (`raw_inputs`).

Without a Gemini key nothing is downloaded and the bot suggests typing the record instead.
`scripts/eval_vision.py` measures accuracy on your own anonymized samples
(see `data/vision_eval/README.md`).

## How forwarded bank notifications work

Forward a card / bank notification (from a bank bot, a channel or an SMS-forwarding app) — or
several at once. `/howto_forward` explains it to users (uz + en).

1. **Sanitize** (`app/bank_parsers/sanitize.py`): card numbers (full or already masked) become
   `****1234`, balance fragments (*balans / balance / qoldiq / остаток / доступно…*) are cut out.
   Only this text is stored (`raw_inputs`), hashed, given to a parser or sent to Gemini.
2. **Duplicate guard**: sha256(user id + normalized sanitized text) is stored on the drafts. If an
   earlier forward is still pending (also after ↩️ Undo, which re-opens it) or saved and not
   deleted, the user gets "already forwarded / already saved" instead of a second draft — no
   LLM call. Cancelled / expired drafts and deleted records don't block a new forward.
3. **Registered parsers** (`app/bank_parsers/registry.py`, first match wins, a crashing parser is
   skipped) → otherwise the **LLM fallback** (`app/ai/prompts/parse_bank_message.v1.txt`:
   debit vs credit, OTP / declined / promotional messages → no transaction). Without a Gemini key
   unknown formats get a friendly hint. Same per-user LLM rate limit as text and photos.
4. Same space suggestion, draft and card as text (`source = bank_forward`). A record without a
   date in the text gets the date the original notification was sent (forward origin).
5. **Bursts**: forwards arriving within `FORWARD_BATCH_WINDOW_SEC` (default 3 s) of each other
   are collected in Redis and shown as one summary card with **✅ Save all** / **👀 Review one by
   one**; a single forward gets the normal card.

**Per-bank parsers are written only from real anonymized samples** in
`tests/fixtures/bank_messages/<source>/` — none are shipped yet, so every notification currently
goes to the LLM fallback. Every sample (`.txt` + expected `.json`) automatically becomes a test;
the format and anonymization rules are in `tests/fixtures/bank_messages/README.md`.

## How voice works

Voice messages and round video notes (up to `STT_MAX_DURATION_SEC`, default 60 s):

1. **Bot** (`app/bot/routers/input_voice.py`) checks Telegram's duration, the user's writable
   spaces, whether the STT worker is up and can serve the user's language (it publishes its status
   to Redis), and a per-user limit (`STT_RATE_LIMIT_PER_MINUTE/DAY`). Then it answers
   "🎧 Listening…" and queues `transcribe` on `expense_tracker:stt` — no inference in the bot.
2. **worker-stt** (`app/workers/stt.py`, own container) downloads the file into a private temp
   dir, converts it with ffmpeg to 16 kHz mono WAV and transcribes it. The temp dir is removed
   in `finally` — audio never outlives the job.
3. **Routing** by the user's language: Uzbek → local cascade (`STT_UZ_PROVIDER=local`), English →
   Groq `whisper-large-v3` (`STT_EN_PROVIDER=groq`). Missing local models → Uzbek falls back to
   Groq if a key is set; English never goes to the Uzbek models unless configured.
4. **Uzbek cascade** (`app/stt/cascade.py`), both models CTranslate2 int8 on CPU via
   faster-whisper, loaded once at worker start:
   [`islomov/rubaistt_v2_medium`](https://huggingface.co/islomov/rubaistt_v2_medium)
   (Whisper medium, Apache-2.0) first; if its `avg_logprob` is below `STT_CASCADE_THRESHOLD`
   (−0.6), its `no_speech_prob` above `STT_NO_SPEECH_THRESHOLD` or the text is empty, the heavier
   [`BuzzASR/uzbek`](https://huggingface.co/BuzzASR/uzbek) (Whisper large-v3, MIT) runs too and
   the better result is kept. Decoding follows the model cards (`language="uz"`, greedy,
   temperature 0; BuzzASR with `repetition_penalty=1.2`, `no_repeat_ngram_size=3`).
5. The transcript goes through **the same pipeline as text** (fast path → Gemini, space
   suggestion, drafts); the card shows a `🎤 "…"` line, and `raw_inputs` keeps the transcript,
   the model used and its `avg_logprob`. Errors edit the placeholder into a friendly message
   with a "type it instead" hint.

```bash
make stt-models        # download + convert both models into the stt_models volume, restart worker-stt
make stt-benchmark     # WER / CER + latency p50/p95 table (data/stt_eval/README.md)
make test-stt          # real-model tests (marked `stt`, never run in CI)
```

`make stt-models` downloads ≈ 6.2 GB from Hugging Face and keeps ≈ 2.4 GB of converted models
(the downloads are deleted after conversion; needs ≈ 6 GB free disk plus ≈ 2–3 GB for the
`stt-tools` image with CPU-only PyTorch, and ≈ 4–7 GB RAM while converting). If a conversion
fails, the original checkpoint is kept and the worker can use it
through the transformers fallback (`STT_IMAGE_TARGET=stt-tools make up`). The admin
(`ADMIN_TG_ID`) can check the worker with `/stt_status`: loaded models, memory, routes, queue
length, job counters and the last error.

### Benchmark

Results on the project's own recordings will be added here (`make stt-benchmark`).

## Budgets, recurring records, export

- **Budgets** (`/budget`): a monthly limit per space and optionally per expense category, in the
  space's base currency (owner / admins). At 80 % and 100 % the author of the record and the
  owner / admins get one warning per month. Progress is shown in `/month` and the Mini App.
- **Recurring records** (`/recurring`): tap "🔁 Make recurring" on a saved record and pick a day of
  the month or week. On the due date (09:00) the bot sends a draft to confirm — it never saves by
  itself. The 31st means the last day of a shorter month.
- **CSV export** (`/export`): one space and period as a UTF-8 CSV that opens in Excel; built in
  memory, available to every member of the space.

## Mini App (dashboard)

A Telegram Mini App (React + Vite + TypeScript in `webapp/`) opened from the bot's menu button or
`/dashboard`: **Overview** (period totals, change vs the same span of the previous period, daily
trend, budget progress, top places, expenses per member), **Categories**
(donut + table, tap a row to see its records), **Records** (infinite list with category / member
/ kind / date filters; tap to change category, space or note, or delete) and **Space** (settings
and members, read-only — management stays in the bot). A space switcher sits on top; the UI
language is the user's bot language, and the theme follows Telegram (light/dark).

**How it fits together.** Caddy serves the built app as static files and proxies `/api/*` to
FastAPI on the same origin (no CORS). Every API request carries `Authorization: tma <initData>`;
the API checks Telegram's HMAC-SHA256 signature (secret = `HMAC_SHA256("WebAppData", BOT_TOKEN)`)
and `auth_date` freshness (`WEBAPP_AUTH_MAX_AGE_SEC`, default 24 h) and only trusts the signed
Telegram user id. Edits go through the same services and permission rules as the bot (viewer:
read-only; member: own records; admin/owner: anyone's; only one's own records can move to another
space). Money travels as integer minor units **in strings** (`"4500000"` = 45 000 so'm) and is
formatted with BigInt — never floats. The API client is hand-written and validates every response
with zod (`webapp/src/api/schemas.ts` mirrors `app/api/schemas.py`); the OpenAPI document is at
`/api/openapi.json` (Swagger UI: `/api/docs`).

**Opening it in Telegram needs a public HTTPS URL.** With `WEBAPP_URL` set to anything else (e.g.
`https://localhost`) the bot logs `bot.webapp_not_configured`, resets the menu button and
`/dashboard` replies "not set up yet". No @BotFather step is needed: the bot sets the menu button
itself at startup (`setChatMenuButton`).

- **Production:** point a domain's A/AAAA record at the server, set `DOMAIN=expense.example.com`,
  `WEBAPP_URL=https://expense.example.com`, `API_BASE_URL=https://expense.example.com/api`, then
  `make up-prod` (Caddy gets a Let's Encrypt certificate automatically; ports 80/443 open).
- **Local testing from your phone (tunnel):** the tunnel terminates TLS, so Caddy serves plain HTTP:
  ```bash
  # .env: DOMAIN=:80
  make up
  cloudflared tunnel --url http://localhost:8180      # or: ngrok http 8180
  # .env: WEBAPP_URL=https://<printed>.trycloudflare.com
  make up                                               # restarts the bot with the new URL
  ```
  Quick tunnels get a new URL on every start — update `WEBAPP_URL` and restart the bot.
- **UI development in a browser:** `make webapp-install`, then
  `make webapp-init-data tg=<your Telegram id>` (writes a signed mock initData into
  `webapp/.env.local`, git-ignored; you must have pressed /start in the bot) and `make webapp-dev`
  → <http://localhost:5173> (Vite proxies `/api` to the API container on :8100). The mock is used
  only by the Vite dev server: production builds drop that code path, and `vite build` refuses to
  run while `VITE_DEV_INIT_DATA` is set.
- Checks: `make webapp-lint webapp-test webapp-build` (also in CI).

## Privacy

`/privacy` (uz + en) tells users the same:

- **Stored:** Telegram id, name, username, language, time zone; spaces, members, categories,
  records; the text of messages sent to create records, the transcript of voice messages (with
  the STT model name), for photos only the caption and the data extracted from the image, and
  for forwarded bank notifications the sanitized text. Images are processed in memory and never
  saved; audio files are deleted right after transcription.
- **Forwarded bank notifications:** card numbers are masked to the last 4 digits and balances
  removed before anything is stored, hashed or sent anywhere.
- **Sent to Google Gemini** (only when `GEMINI_API_KEY` is set and `AI_FEATURES_ENABLED=true`):
  photos with captions, forwarded notifications in formats no local parser knows, and messages
  that the local fast path can't parse, together with the names of the user's spaces and
  categories. **On the Gemini free tier Google may use submitted
  data to improve its products.** Simple `<what> <amount>` messages never leave the server.
- **Mini App:** the dashboard talks only to this server (no analytics, no third-party requests
  except Telegram's own `telegram-web-app.js`). It shows the same data as the bot.
- **Exchange rates** are fetched from the CBU (and Frankfurter); no personal data is sent.
- **Voice:** Uzbek is transcribed on our own server with open-source models (sent to Groq only
  when the local models are unavailable and `GROQ_API_KEY` is set); English is transcribed by
  **Groq**. The transcript then follows the text path (fast path, else Gemini).
- `AI_FEATURES_ENABLED=false` turns off every AI call (text LLM, photos, unknown notification
  formats).
- **`/delete_me`** (two confirmations) deletes the personal space, every owned space without other
  members, memberships, drafts, raw messages / transcripts, hints, recurring rules and the profile.
  Records added to other people's spaces stay in the group's totals without an author. It is
  refused while the user owns a shared space with other members.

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

Layered, dependencies point inward: `bot / api / workers → services → repositories → models`,
with pure rules in
`app/domain` (money in minor units, role/permission matrix, enums). Handlers contain no SQL or
business logic; services check permissions and flush, and the bot's DB middleware (or the API
route, for writes) owns the transaction (commit on success, rollback on error).

## License

MIT
