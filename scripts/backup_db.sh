#!/bin/sh
# Dump the PostgreSQL database of the compose stack and delete old dumps. For cron: docs/DEPLOY.md.
#
#   scripts/backup_db.sh [directory] [days to keep]      # default: ./backups 14
#
# The dump is written to a temp name, checked with `pg_restore --list` and renamed, so a file
# ending in .dump is always complete. Old dumps are deleted only after a successful new one.
set -eu
umask 077 # dumps hold personal data

cd "$(dirname "$0")/.."
dir=${1:-backups}
keep_days=${2:-14}
case $keep_days in '' | *[!0-9]*) echo "days to keep must be a number" >&2; exit 2 ;; esac

mkdir -p "$dir"
file="$dir/expense_tracker_$(date -u +%Y%m%dT%H%M%SZ).dump"
trap 'rm -f "$file.partial"' EXIT

docker compose exec -T postgres sh -c 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' >"$file.partial"
docker compose exec -T postgres pg_restore --list <"$file.partial" >/dev/null
mv "$file.partial" "$file"
find "$dir" -name 'expense_tracker_*.dump' -type f -mtime +"$keep_days" -delete
echo "$file"
