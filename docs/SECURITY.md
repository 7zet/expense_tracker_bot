# Security

**This is a self-review by the project's author (December 2026), done with AI assistance. It is not
an external audit or a penetration test.**

## Reporting a vulnerability

Please report privately through GitHub: the repository's **Security** tab → **Report a vulnerability**.
Do not open a public issue with details. If the button is missing, open an issue that only asks for a
private contact.

## Scope and method

Reviewed: the bot, API, workers, Mini App, migrations, Docker and Caddy configuration, CI and the git
history. Method: reading the code, tests that reproduce suspected problems, a secret-pattern scan of
all commits, and dependency audits (`make audit`: no known vulnerabilities on 2026-12-12).

Not covered: Telegram, Google, Groq and GitHub themselves, the operating system of the server, load
testing, and the inside of third-party speech models.

## Threat model

| Asset | Who might attack it | Main defences |
|---|---|---|
| Records of other users | A Telegram user forging callback data or API ids | Membership and role checks in services; "not found" for foreign ids |
| Shared spaces | Former or low-rank members | Role matrix, rank rule, invites tied to their creator's rights |
| Mini App sessions | Anyone on the internet | HMAC check of `initData`, age limit, only the signed Telegram id is used |
| Server and AI quota | Spammers, crafted files, hostile model output | Rate limits, size and duration limits, ffmpeg restrictions, validation of all model output |
| Bot token, API keys | Readers of logs, images or the repository | Environment only, log redaction, ignored files |
| Card numbers, balances | Anyone who later reads the database; AI providers | Masking before storage and before sending |

Trusted: the server's administrator, who can read the database.

## Findings

All findings below are fixed and, where a test is named, covered by a regression test.

| # | Severity | Finding | Fix | Test |
|---|---|---|---|---|
| 1 | High | Two simultaneous taps on Save (or Save and Save all) created two records | Row locks (`81b9c5f`) | `test_races.py` |
| 2 | High | Development ports for Redis and PostgreSQL were open to the local network; write access to the job queue means code execution | Bound to `127.0.0.1` (`df15559`); the production file never published them | — |
| 3 | High | A removed or demoted admin could rejoin with an invite link they had made | Links are revoked and the creator's rights checked on use (`81b9c5f`) | `test_phase4_services.py` |
| 4 | Medium | In a group chat the bot would have processed and stored other people's messages | Only private chats are handled (`9d43bb5`) | `test_security.py` |
| 5 | Medium | Card numbers in typed text, captions and transcripts were stored and sent unmasked | Masked in every channel (`9d43bb5`) | `test_security.py`, `test_security_limits.py` |
| 6 | Medium | Concurrent ownership transfers could leave two owners; a role change could use a role already lost | Space lock and fresh roles (`81b9c5f`) | `test_races.py` |
| 7 | Medium | No general rate limit for the bot or the Mini App API | Per-user limits, 120 per minute by default (`9d43bb5`) | `test_security_limits.py` |
| 8 | Medium | ffmpeg accepted any container and protocol, including playlists that refer to other files | Protocol and format allow-lists (`9d43bb5`) | `test_security.py` |
| 9 | Low | Double undo and double "make recurring" had a double effect | Row locks (`81b9c5f`) | `test_races.py` |
| 10 | Low | A malformed signature, huge ids, extreme dates, NUL characters or huge amounts caused internal errors | Bounded and validated input (`9d43bb5`) | `test_security_limits.py`, `test_security.py` |
| 11 | Low | User, chat and file ids of voice jobs stayed in Redis for an hour, also after `/delete_me` | Job results are not kept (`9d43bb5`) | `test_phase6_voice.py` |
| 12 | Low | Some library log lines bypassed our formatter; nothing masked credentials in tracebacks | One formatter with redaction (`9d43bb5`). No leaked token was found in the logs checked | `test_security.py` |
| 13 | Low | CSV formula protection missed cells starting with whitespace | Checked after trimming (`9d43bb5`) | `test_security.py` |
| 14 | Low | Containers had default capabilities and a writable file system; the API had no body limit | Read-only, no capabilities, `no-new-privileges`, 64 KB limit, stricter headers (`df15559`) | Checked on the running stack |

Checked without findings: SQL injection (only ORM and bound parameters), HTML escaping in bot
messages, permission checks for callback and API ids, invite use limits, duplicate budget warnings,
double runs of recurring rules, and removal of temporary files. No secret was found in the git history.

## Rate limits

| What | Default | When Redis is down |
|---|---|---|
| Bot updates | 120 per minute per user | Allowed |
| Mini App API | 120 per minute per user, then `429 rate_limited` | Allowed |
| Gemini calls | 6 per minute, 200 per day per user | Request fails |
| Voice messages | 4 per minute, 100 per day per user | Voice is unavailable |

The general limits fail open: they protect availability, and authentication and permissions do not
use Redis. Requests without a valid signature are refused before they are counted.

## Accepted and residual risks

- **`initData` can be reused until it expires** (24 h by default) by someone who already has it.
  Telegram offers no revocation; shorten `WEBAPP_AUTH_MAX_AGE_SEC` if needed.
- **AI providers see content.** On the Gemini free tier Google may use it to improve products.
- **Masking is pattern-based.** Unusual card formats can slip through, and a balance in typed text is
  removed only when a card number is present too. Card numbers inside photos are visible to the
  vision model; only the stored result is masked.
- **Data is not encrypted by the application.** Use disk encryption and protect backups.
- **Deleted records and closed drafts stay in the database** until `/delete_me` or until the space is
  deleted. Backups keep deleted accounts until they rotate out.
- **No limit on how many spaces or invite links one user creates**, beyond the general rate limit.
- **Services trust the internal Docker network**: Redis has no password, and `.env.example` contains
  a default database password. Neither port is published in production; change the password anyway
  ([DEPLOY](DEPLOY.md)).
- **GitHub Actions are pinned by version tag**, not by commit. The workflow token is read-only.
