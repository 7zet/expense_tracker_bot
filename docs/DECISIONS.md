# Design decisions

The decisions that shape the code, with the reason and the price. Details of how things work are in
[HOW_IT_WORKS.md](HOW_IT_WORKS.md).

## Product

| Decision | Why | Trade-off |
|---|---|---|
| Every input becomes a draft; only a tap saves it | Trust matters more than full automation when money is involved | One extra tap per record |
| Undo (10 min) re-opens the draft and forgets what was learned from it | A mistaken save must not teach the space suggestion | Undo and delete are separate paths |
| No debt splitting | A different product; shared budgets do not need it | Some groups will miss it |
| Bank parsers only from real samples | A guessed format fails silently, with wrong amounts | Until samples exist every notification costs an LLM call |
| Private chats only | In a group the bot would store messages of people who never agreed | No group features |

## Architecture

| Decision | Why | Trade-off |
|---|---|---|
| Layers `bot / api / workers → services → repositories → models`, pure rules in `domain` | Bot and Mini App share the same permission checks; rules are testable without a database | More files per feature |
| Services flush, the edge commits (bot middleware, API write routes) | Use-cases compose into one transaction | Callers have to know it |
| Messages to other people are sent after commit, best effort | Nobody hears about a record that was rolled back; a blocked bot cannot undo a save | A crash right after commit loses a notification |
| Row locks for read-check-write use-cases | Updates run concurrently: two taps on Save would create two records | Short waits on the same row |
| Separate queue and container for speech-to-text | Inference is CPU-bound and must not block the bot | One more container |
| Long polling instead of a webhook | No public endpoint for the bot itself | One bot process |
| Enums as `VARCHAR` + `CHECK` | New values do not need `ALTER TYPE` | Slightly larger rows |

## Money and exchange rates

| Decision | Why | Trade-off |
|---|---|---|
| Integer minor units in the database, `Decimal` in code, strings in JSON, BigInt in the browser | Binary floats cannot hold most amounts exactly | Formatting helpers on both sides |
| The rate is stored with the record and never recomputed | Old reports must not change | The base currency can change only while a space has no records |
| Exception: a *stale* rate (both sources down) is replaced once a fresh one exists | It was provisional from the start | A converted amount can change once |
| CBU is the source of truth, Frankfurter's CBU data the fallback | Official, free, no key | Two formats to parse |
| A record's rate is that of its calendar day in Tashkent | CBU publishes per Tashkent day | Users elsewhere may expect their own day |
| No known rate → the record is saved as "rate pending" and left out of totals, with a visible count | Better than a wrong total | Totals can be incomplete for a while |

## AI

| Decision | Why | Trade-off |
|---|---|---|
| A conservative local parser runs first | Most messages are "taxi 25k": free, private, no network | Anything ambiguous goes to the LLM |
| Two schemas: untrusted model output → validated transaction | A model can return any amount, currency or id | Validation code next to the JSON schema |
| Prompts are versioned files | A change is reviewable and can be compared | — |
| Space suggestion: explicit mention → learned rule (≥ 3 times, ≥ 80 %) → LLM → active space | Predictable first, clever last | The rule needs a few records to start |
| Without keys the bot starts and explains what is missing | Never crash on configuration | — |

## Speech-to-text

| Decision | Why | Trade-off |
|---|---|---|
| Two Uzbek fine-tunes as a cascade, the heavy one only when the light one is unsure | Intended to spend CPU only where it helps; not benchmarked yet | Two models in memory (or lazy loading) |
| Deterministic decoding (temperature 0) | Keeps the log-probability a usable signal and the benchmark repeatable | No retry by sampling |
| English never falls back to the Uzbek models | They were not trained for it | No English voice without Groq |
| Models live in a volume, not in the image | Several GB, changed rarely | A one-time conversion step |

## Security and privacy

| Decision | Why | Trade-off |
|---|---|---|
| Roles are checked in services, never only in handlers | Callback data and API ids can be forged | — |
| Invite links count only while their creator could still invite | A removed admin must not come back through an old link | Links of a departed admin must be recreated |
| `/delete_me` keeps live records in other people's spaces, without an author | They are part of the group's totals | Stated clearly before confirming |
| Masking prefers false positives in forwarded messages, precision in typed text | "2x5000" is a price, not a card | A pasted balance without a card number is not removed |
| General throttles fail open when Redis is down; authentication never depends on it | A cache outage should not lock everyone out | No throttling during the outage |

## Tooling

| Decision | Why | Trade-off |
|---|---|---|
| Translations compiled in memory at start | No stale `.mo` files; one path for dev, tests and Docker | Slightly slower start |
| Missing translations fail a test (bot) or the type check (Mini App) | Two complete languages are a feature | Every text change touches both |
| Integration tests use real PostgreSQL and Redis | Locks, upserts and cascades cannot be mocked honestly | Tests need two containers |
| Migrations run in a one-shot service before the app starts | No race between containers | Rolling back needs a manual step ([DEPLOY](DEPLOY.md#roll-back)) |
