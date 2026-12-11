"""Invite tokens and deep links (CLAUDE.md §2.1).

A deep link is `https://t.me/<bot>?start=inv_<token>`. Telegram allows at most 64 characters
from `A-Za-z0-9_-` in the start parameter; the token comes from :func:`secrets.token_urlsafe`
(that exact alphabet), so `inv_` + 32 characters stays far below the limit.
"""

from __future__ import annotations

import re
import secrets
from datetime import timedelta
from typing import Final

INVITE_PREFIX: Final = "inv_"
TOKEN_BYTES: Final = 24  # → 32 URL-safe characters, 192 bits of entropy
TOKEN_LENGTH: Final = 32
START_PARAM_MAX_LENGTH: Final = 64  # Telegram limit for ?start=

DEFAULT_EXPIRY: Final = timedelta(days=7)
DEFAULT_MAX_USES: Final = 10
EXPIRY_CHOICES_DAYS: Final = (1, 7, 30)
MAX_USES_CHOICES: Final = (1, 5, 10, 50)
MAX_USES_LIMIT: Final = 100

_START_PARAM: Final = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_TOKEN: Final = re.compile(rf"^[A-Za-z0-9_-]{{{TOKEN_LENGTH}}}$")


def generate_token() -> str:
    token = secrets.token_urlsafe(TOKEN_BYTES)
    assert len(token) == TOKEN_LENGTH  # noqa: S101 - token_urlsafe(24) is always 32 chars
    return token


def start_param(token: str) -> str:
    param = INVITE_PREFIX + token
    if not _START_PARAM.match(param):  # pragma: no cover - generate_token() never does this
        raise ValueError("invalid start parameter")
    return param


def invite_link(bot_username: str, token: str) -> str:
    return f"https://t.me/{bot_username}?start={start_param(token)}"


def parse_invite_param(param: str | None) -> str | None:
    """`inv_<token>` → token; None for anything else (other payloads, malformed, oversized)."""
    if not param or len(param) > START_PARAM_MAX_LENGTH or not _START_PARAM.match(param):
        return None
    if not param.startswith(INVITE_PREFIX):
        return None
    token = param.removeprefix(INVITE_PREFIX)
    return token if _TOKEN.match(token) else None


def is_invite_param(param: str | None) -> bool:
    """True for anything that *looks* like an invite (even a broken one) — to explain errors."""
    return bool(param) and str(param).startswith(INVITE_PREFIX)
