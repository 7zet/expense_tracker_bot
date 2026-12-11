"""Sign a Telegram Mini App initData string for **local** webapp development.

Outside Telegram there is no initData, so `npm run dev` in a plain browser can't call the API.
This prints a correctly signed string for one Telegram user (signed with BOT_TOKEN from .env,
exactly like Telegram does); put it into `webapp/.env.local`:

    echo "VITE_DEV_INIT_DATA=$(uv run python scripts/dev_init_data.py --tg-id 123456789)" \\
        > webapp/.env.local

It expires after WEBAPP_AUTH_MAX_AGE_SEC (default 24 h). Refuses to run with APP_ENV=prod, and
`vite build` refuses to build while VITE_DEV_INIT_DATA is set.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # `python scripts/dev_init_data.py` from the repo root
    sys.path.insert(0, str(ROOT))

from app.api.init_data import sign  # noqa: E402
from app.config import get_settings  # noqa: E402


def build_init_data(
    tg_id: int, bot_token: str, *, first_name: str = "Dev", now: datetime | None = None
) -> str:
    fields = {
        "user": json.dumps({"id": tg_id, "first_name": first_name}, separators=(",", ":")),
        "auth_date": str(int((now or datetime.now(UTC)).timestamp())),
    }
    fields["hash"] = sign(fields, bot_token)
    return urlencode(fields)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tg-id", type=int, required=True, help="your Telegram user id")
    parser.add_argument("--name", default="Dev", help="first_name inside the signed user")
    args = parser.parse_args(argv)

    settings = get_settings()
    if settings.is_prod:
        sys.stderr.write("refusing to sign initData with APP_ENV=prod\n")
        return 2
    token = settings.bot_token.get_secret_value()
    if not token:
        sys.stderr.write("BOT_TOKEN is not set (.env)\n")
        return 2
    sys.stdout.write(build_init_data(args.tg_id, token, first_name=args.name) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
