# Expense Tracker with AI

[![CI](https://github.com/7zet/expense_tracker_bot/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/7zet/expense_tracker_bot/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A Telegram bot and Mini App for tracking expenses and income in Uzbek and English.
**You almost never fill in a form: send a text, a voice message, a screenshot or a forwarded bank
notification, and confirm the result with one tap.**

## Problem and solution

Expense trackers fail because of typing: open an app, pick a category, enter an amount, repeat five
times a day. People in Uzbekistan also juggle so'm and foreign currencies, shared family budgets and
card notifications that already contain everything needed.

This bot lives where those messages already are. Every input goes through one pipeline that turns it
into a structured **draft**. Nothing is saved silently: the user sees a card and confirms, edits or
cancels it.

> **Screenshots / GIF: to be added.** Planned: voice message → card → saved; forwarded notifications
> → "Save all"; Mini App overview in light and dark.

## Features

- **Four input channels**: text (`taksi 25k`, `obed 45 ming`, `coffee 3$`), voice, photos of receipts
  and payment screens, forwarded bank notifications (several at once → one "Save all" card).
- **Shared spaces**: personal, team, trip (archives itself with a summary) and project, with
  owner / admin / member / viewer roles and expiring invite links.
- **Space suggestion** learned from earlier choices: the same merchant keeps going to the same space.
- **Automatic conversion** with official Central Bank of Uzbekistan rates, stored as a snapshot.
- **Reports, budgets** (80 % / 100 % warnings), **recurring records**, **CSV export**.
- **Mini App dashboard**: totals, trend, categories, filterable records, light editing.
- **Privacy**: `/privacy`, `/delete_me`, card numbers masked, no image or audio kept.
- Everything in **Uzbek and English**; a test fails if a translation is missing.

## Architecture

```mermaid
flowchart LR
    TG([Telegram]) <-->|long polling| BOT[bot<br/>aiogram 3]
    WEB([Mini App<br/>React]) -->|HTTPS| CADDY[Caddy]
    CADDY -->|/api| API[api<br/>FastAPI]
    BOT --> S[services + domain]
    API --> S
    JOBS[worker-jobs<br/>rates, recurring, trips] --> S
    STT[worker-stt<br/>ffmpeg, Whisper] --> S
    S --> PG[(PostgreSQL)]
    BOT -->|voice jobs| R[(Redis<br/>FSM, cache, arq)]
    R --> STT
    R --> JOBS
    BOT --> GEM[Gemini]
    STT --> GEM
    STT -->|English| GROQ[Groq]
    JOBS --> CBU[CBU / Frankfurter]
```

Layers depend inward only: `bot / api / workers → services → repositories → models`, with pure rules
(money, permissions, parsing) in `app/domain`. Handlers contain no SQL and no business rules, so the
bot and the Mini App share the same permission checks.

### From input to record

```mermaid
sequenceDiagram
    actor U as User
    participant B as Bot
    participant P as Parser
    participant D as Database
    U->>B: "obed 45 ming evosda"
    B->>P: fast path (regex), else LLM
    P-->>B: validated transaction(s)
    B->>D: draft (expires in 24 h)
    B-->>U: card: amount, category, space
    U->>B: Save
    B->>D: record + exchange-rate snapshot
    B-->>U: saved, Undo for 10 min
```

More detail per channel: [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md).

## Tech stack

| Area | Choice |
|---|---|
| Bot | Python 3.12, aiogram 3, gettext (uz / en) |
| API | FastAPI, Telegram `initData` signature auth |
| Mini App | React 19, TypeScript (strict), Vite, Recharts, zod |
| Data | PostgreSQL 16, SQLAlchemy 2 async, Alembic; Redis 7 |
| Background jobs | arq, two queues (general, speech-to-text) |
| AI | Gemini (text and vision) with JSON schema output, validated again on our side |
| Speech-to-text | faster-whisper (CTranslate2 int8, CPU) for Uzbek, Groq Whisper for English |
| Delivery | Docker Compose, Caddy (automatic HTTPS), GitHub Actions |

## Speech-to-text

Uzbek runs locally on a CPU as a cascade of two open-source fine-tunes: the lighter
[rubaistt_v2_medium](https://huggingface.co/islomov/rubaistt_v2_medium) first, and the heavier
[BuzzASR/uzbek](https://huggingface.co/BuzzASR/uzbek) only when the first is unsure (low average
log-probability, probable silence or empty text). The better result wins. Inference has its own
container, so it cannot block the bot. English goes to Groq `whisper-large-v3`.

**Benchmark: not measured yet.** It needs real recordings
([format](data/stt_eval/README.md)); `make stt-benchmark` prints this table:

| Configuration | WER | CER | Latency p50 | Latency p95 |
|---|---|---|---|---|
| rubaistt only | not measured yet | not measured yet | not measured yet | not measured yet |
| BuzzASR only | not measured yet | not measured yet | not measured yet | not measured yet |
| Cascade | not measured yet | not measured yet | not measured yet | not measured yet |
| Groq whisper-large-v3 | not measured yet | not measured yet | not measured yet | not measured yet |

The cascade threshold (−0.6) is a starting value to be tuned with the same script, not a measured
optimum.

## Design decisions

- **Draft first, always.** AI output is a suggestion; only a tap creates a record.
- **Never trust the model.** Amounts arrive as decimal strings, and ids must belong to the user.
- **No floats for money**: integer minor units in the database, strings in JSON, BigInt in the browser.
- **Rates are snapshots.** A report from last month does not change when the rate does.
- **No guessed bank formats.** Parsers are written only from real samples.
- **Cheap path first.** Simple messages are parsed locally, without an API call.

Reasons and trade-offs: [docs/DECISIONS.md](docs/DECISIONS.md).

## Run it locally

Needs Docker with Compose v2, [uv](https://docs.astral.sh/uv/) and GNU Make.

```bash
cp .env.example .env     # set BOT_TOKEN and BOT_USERNAME (from @BotFather)
make up                  # build, migrate, start everything with hot reload
make logs s=bot
```

Send `/start`, then `taksi 25k`. Without any API key only such simple text messages work; the rest
answers with a hint:

| To enable | Do |
|---|---|
| Free-form text, photos, forwarded notifications | set `GEMINI_API_KEY` |
| English voice | set `GROQ_API_KEY` |
| Uzbek voice | run `make stt-models` once (large download, see [DEPLOY](docs/DEPLOY.md#speech-to-text-models)) |

Development ports listen on `127.0.0.1` only: API 8100, Caddy 8180 / 8543, PostgreSQL 55432, Redis
56379. `make help` lists all targets.

## Mini App

Telegram opens Mini Apps only from a public HTTPS address. Use a domain
([docs/DEPLOY.md](docs/DEPLOY.md)) or, for a test on your phone, a
[tunnel](docs/HOW_IT_WORKS.md#mini-app-dashboard). Until `WEBAPP_URL` is set, `/dashboard` says that
it is not configured.

## Deploy

One server with Docker is enough: [docs/DEPLOY.md](docs/DEPLOY.md) covers setup, HTTPS, backups with
a restore procedure, updates, rollback and troubleshooting.

## Tests and CI

```bash
make services                         # PostgreSQL and Redis for integration tests
make lint typecheck test              # ruff, mypy, pytest
make webapp-lint webapp-test          # eslint, tsc, vitest
make audit                            # known vulnerabilities in dependencies
```

Integration tests use real PostgreSQL and Redis, including tests that overlap two transactions to
prove that double taps are safe. External services are faked. CI runs lint, types, tests, the webapp
build and the image builds on every push. Tests with real speech models (`make test-stt`) are run by
hand, not in CI.

## Privacy and security

- Photos are processed in memory; voice files are deleted right after transcription. Only the
  caption, extracted data or transcript is stored.
- Complete card numbers are masked; forwarded notifications also lose balances before they are stored
  or sent.
- **On the Gemini free tier, Google may use submitted data to improve its products.**
  `AI_FEATURES_ENABLED=false` turns off all Gemini calls. English voice is sent to Groq; Uzbek voice
  only when the local models are missing and a Groq key is set.
- `/delete_me` deletes the account. Records added to other people's spaces stay there without an
  author.

Threat model, findings and how to report a vulnerability: [docs/SECURITY.md](docs/SECURITY.md).

## Status and roadmap

All planned features are implemented. Not done yet:

- [ ] Parsers for specific banks: they need real anonymized samples
      ([how to add one](tests/fixtures/bank_messages/README.md)). Until then every notification goes
      to the LLM.
- [ ] Speech benchmark on real recordings, then threshold tuning.
- [ ] Accuracy check of receipt reading on real images ([format](data/vision_eval/README.md)).
- [ ] Screenshots and a demo GIF.

Out of scope on purpose: splitting debts, direct bank APIs, other languages.

## License

[MIT](LICENSE)
