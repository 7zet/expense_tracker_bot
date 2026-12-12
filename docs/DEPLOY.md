# Deployment

One Linux server running Docker Compose. Commands are run from the repository directory.

> The Makefile uses the development overlay by default. On a server, set this once per shell (or in
> `~/.profile`), and every target works on the production stack:
> ```bash
> export COMPOSE="docker compose"
> ```

## Requirements

- Linux with Docker Engine, Compose v2, git and GNU Make
- A domain name, with ports 80 and 443 reachable
- A bot token from [@BotFather](https://t.me/BotFather)

| | Without local Uzbek speech | With it |
|---|---|---|
| RAM | 2 GB | 8 GB (conversion needs an estimated 4–7 GB) |
| Free disk | 10 GB | 25 GB |

These are estimates, not measurements of a production load. The development stack used about 1 GB of RAM when idle
without speech models.

## First-time setup

1. **DNS**: point an A (and AAAA) record of your domain at the server.
2. **Firewall**: allow SSH, 80/tcp and 443/tcp. The stack publishes nothing else. Docker's published
   ports bypass `ufw` rules, so do not use the development overlay on a server.
3. **Code and settings**:
   ```bash
   git clone https://github.com/7zet/expense_tracker_bot.git
   cd expense_tracker_bot
   cp .env.example .env
   chmod 600 .env
   openssl rand -hex 24        # a database password
   ```
   Edit `.env`:
   ```ini
   APP_ENV=prod
   BOT_TOKEN=...
   BOT_USERNAME=...
   ADMIN_TG_ID=...                       # your numeric Telegram id, for alerts and /stt_status
   POSTGRES_PASSWORD=<the password>
   DATABASE_URL=postgresql+asyncpg://expense_tracker:<the password>@postgres:5432/expense_tracker
   DOMAIN=expense.example.com
   WEBAPP_URL=https://expense.example.com
   API_BASE_URL=https://expense.example.com/api
   ```
   Set the password **before the first start**: PostgreSQL reads it only when it creates its volume.
4. **Start**:
   ```bash
   make up-prod
   docker compose ps -a        # migrate: Exited (0), everything else: Up
   curl https://expense.example.com/health
   ```
   Caddy requests the certificate on the first start. The bot sets its commands and menu button itself.
5. Send `/start` to the bot, then `/dashboard`.

## Settings

[.env.example](../.env.example) lists every variable with comments. The ones to decide on:

| Variable | Meaning |
|---|---|
| `GEMINI_API_KEY`, `GEMINI_MODEL` | AI parsing of text, photos and notifications; empty key = simple text only |
| `AI_FEATURES_ENABLED` | `false` turns off all Gemini calls |
| `GROQ_API_KEY` | English voice, and the fallback for Uzbek voice |
| `STT_SECONDARY_LAZY` | `true` loads the heavy Uzbek model on first use and saves memory until then |
| `STT_MAX_JOBS` | Voice messages transcribed in parallel |
| `LLM_RATE_LIMIT_*`, `STT_RATE_LIMIT_*` | Per-user limits for AI and voice |
| `BOT_RATE_LIMIT_PER_MINUTE`, `API_RATE_LIMIT_PER_MINUTE` | Per-user limits for the bot and the Mini App API |
| `WEBAPP_AUTH_MAX_AGE_SEC` | How long an opened Mini App stays signed in |
| `LOG_LEVEL` | `INFO` by default |

After a change run `make up-prod`: it recreates the containers whose settings changed.

## Speech-to-text models

```bash
make stt-models
```

Downloads both Uzbek models (about 6.2 GB), converts them into the `stt_models` volume (about 2.4 GB)
and restarts the worker. It needs about 6 GB of free disk for the models and 2–3 GB for the tools
image. These figures come from the model sizes; the conversion has not been run as part of this guide.
Only the lighter model: `make stt-models args="--only primary"`.

If a conversion fails, the original model is kept and can be used through the transformers fallback:
put `STT_IMAGE_TARGET=stt-tools` into `.env` and run `make up-prod`.

Check with `/stt_status` in the bot (admin only).

## Backups

```bash
scripts/backup_db.sh                          # ./backups, keeps 14 days
scripts/backup_db.sh /var/backups/expense 30  # another directory and retention
```

The script writes a compressed dump readable only by its owner, checks that it is complete, and only
then deletes old ones. Daily at 03:30, from `crontab -e` of the user who runs Docker:

```cron
30 3 * * * /home/deploy/expense_tracker_bot/scripts/backup_db.sh /home/deploy/backups 14 >>/home/deploy/backup.log 2>&1
```

Copy the dumps to another machine, encrypted: they contain personal data. Keep a copy of `.env`
separately. Redis holds only short-lived state, and models can be downloaded again.

### Test a backup

Restores into a scratch database next to the live one, which is not touched:

```bash
DUMP=backups/expense_tracker_<time>.dump
docker compose exec -T postgres sh -c 'createdb -U "$POSTGRES_USER" restore_check'
docker compose exec -T postgres sh -c 'pg_restore --exit-on-error --no-owner -U "$POSTGRES_USER" -d restore_check' <"$DUMP"
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d restore_check -c "SELECT count(*) FROM users"'
docker compose exec -T postgres sh -c 'dropdb -U "$POSTGRES_USER" restore_check'
```

### Restore for real

**Replaces the live database.** Make a fresh dump first, if the database still works.

```bash
docker compose stop bot api worker-jobs worker-stt
docker compose exec -T postgres sh -c 'dropdb --force -U "$POSTGRES_USER" "$POSTGRES_DB"'
docker compose exec -T postgres sh -c 'createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
docker compose exec -T postgres sh -c 'pg_restore --exit-on-error --no-owner -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <"$DUMP"
make up-prod
```

Accounts deleted with `/delete_me` after the dump was made come back and have to be deleted again.

## Update

```bash
scripts/backup_db.sh
git rev-parse HEAD              # note it for a rollback
git pull --ff-only
make up-prod                    # builds, migrates, restarts
docker compose ps -a
```

## Roll back

If the update contained no migration, go back to the old commit:

```bash
git checkout <old commit>
make up-prod
```

With a migration, the safest way is to **restore the dump** made before the update (above) after
checking out the old commit. To keep newer data, downgrade instead, while the new code is still
checked out:

```bash
docker compose stop bot api worker-jobs worker-stt
docker compose run --rm migrate alembic current
docker compose run --rm migrate alembic downgrade <old revision>
git checkout <old commit>
make up-prod
```

> **Warning:** downgrading below `9406c7dce9dc` permanently deletes budgets, recurring rules and
> **every record whose author deleted their account**, because the older schema requires an author.
> Make a backup first.

## Logs and monitoring

```bash
docker compose logs -f --tail=100 bot        # or: make logs s=bot
docker compose ps
```

Logs are JSON, rotated at 10 MB with 5 files per container.

- `/health` answers when the API is up (it does not check the database); point an uptime monitor at it.
- With `ADMIN_TG_ID` set, the bot reports unexpected errors (the same one at most once an hour) and
  exchange-rate sources that fail three times in a row.
- `/stt_status` shows models, memory, queue length and the last error of the speech worker.
- The bot and the workers have no container health check. Docker restarts them if they exit.

## Troubleshooting

| Symptom | Check |
|---|---|
| Bot does not answer | `docker compose logs bot`. `BOT_TOKEN is not set`: fill `.env`. `Conflict: terminated by other getUpdates`: another copy uses the same token |
| `migrate` did not exit with 0 | `docker compose logs migrate`. `password authentication failed`: the password in `DATABASE_URL` differs from the one PostgreSQL was created with |
| No certificate | `docker compose logs caddy`; DNS must point here and port 80 must be open |
| `/dashboard` says "not set up yet" | `WEBAPP_URL` must be a public `https://` address; then `make up-prod` |
| Mini App shows "session expired" | Reopen it. If it persists, check the server clock and that the API uses the same `BOT_TOKEN` |
| Free-form text or photos only get a hint | `GEMINI_API_KEY` is empty or `AI_FEATURES_ENABLED=false` |
| Voice is "not available" | `/stt_status`: models missing (`make stt-models`) or no `GROQ_API_KEY` |
| Speech worker restarts | Probably out of memory: `STT_SECONDARY_LAZY=true`, `STT_MAX_JOBS=1` |
| "Rate pending" on records | `docker compose logs worker-jobs`; it is filled in after the next successful fetch |

To change the database password later, run `ALTER USER expense_tracker PASSWORD '...'` in `make psql`,
update `.env`, then `make up-prod`. **`docker compose down -v` deletes the database.**
