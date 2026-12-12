"""Telegram Mini App `initData` validation.

https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app

    data_check_string = "\\n".join(f"{key}={value}" for every field except `hash`, sorted by key)
    secret_key        = HMAC_SHA256(key="WebAppData", msg=bot_token)
    valid            <=> hex(HMAC_SHA256(key=secret_key, msg=data_check_string)) == hash

`auth_date` must also be recent: a leaked initData string stops working after `max_age`.
Only the Telegram user id signed here is trusted — never an id sent by the client.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Final
from urllib.parse import parse_qsl

# Allow a little clock skew between Telegram and this server.
FUTURE_SKEW: Final = timedelta(minutes=5)
MAX_INIT_DATA_LENGTH: Final = 8192


class InitDataErrorCode(StrEnum):
    MISSING = "init_data_missing"
    INVALID = "init_data_invalid"
    EXPIRED = "init_data_expired"


class InitDataError(Exception):
    def __init__(self, code: InitDataErrorCode, message: str) -> None:
        self.code = code
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class WebAppUser:
    id: int
    first_name: str | None
    username: str | None
    language_code: str | None


@dataclass(frozen=True, slots=True)
class WebAppInitData:
    user: WebAppUser
    auth_date: datetime
    query_id: str | None


def secret_key(bot_token: str) -> bytes:
    return hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()


def data_check_string(fields: dict[str, str]) -> str:
    return "\n".join(f"{key}={fields[key]}" for key in sorted(fields) if key != "hash")


def sign(fields: dict[str, str], bot_token: str) -> str:
    """The `hash` Telegram would put on these fields (used by tests and the dev helper)."""
    return hmac.new(
        secret_key(bot_token), data_check_string(fields).encode(), hashlib.sha256
    ).hexdigest()


def _parse_user(raw: str | None) -> WebAppUser:
    if not raw:
        raise InitDataError(InitDataErrorCode.INVALID, "no user in initData")
    try:
        data = json.loads(raw)
        user_id = data["id"]
    except (ValueError, KeyError, TypeError) as exc:
        raise InitDataError(InitDataErrorCode.INVALID, "malformed user") from exc
    if not isinstance(user_id, int) or isinstance(user_id, bool) or user_id <= 0:
        raise InitDataError(InitDataErrorCode.INVALID, "malformed user id")

    def text(key: str) -> str | None:
        value = data.get(key)
        return value if isinstance(value, str) else None

    return WebAppUser(
        id=user_id,
        first_name=text("first_name"),
        username=text("username"),
        language_code=text("language_code"),
    )


def validate_init_data(
    init_data: str | None,
    *,
    bot_token: str,
    max_age: timedelta,
    now: datetime | None = None,
) -> WebAppInitData:
    """Check the signature and freshness of `initData`; raise :class:`InitDataError`."""
    if not init_data:
        raise InitDataError(InitDataErrorCode.MISSING, "initData is missing")
    if not bot_token:
        raise InitDataError(InitDataErrorCode.INVALID, "server has no bot token")
    if len(init_data) > MAX_INIT_DATA_LENGTH:
        raise InitDataError(InitDataErrorCode.INVALID, "initData is too long")
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError as exc:
        raise InitDataError(InitDataErrorCode.INVALID, "malformed initData") from exc
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise InitDataError(InitDataErrorCode.INVALID, "duplicate fields")
    received = fields.get("hash", "")
    if not hmac.compare_digest(sign(fields, bot_token).encode(), received.encode()):
        raise InitDataError(InitDataErrorCode.INVALID, "bad signature")

    try:
        auth_date = datetime.fromtimestamp(int(fields["auth_date"]), tz=UTC)
    except (KeyError, ValueError, OverflowError, OSError) as exc:
        raise InitDataError(InitDataErrorCode.INVALID, "bad auth_date") from exc
    now = now or datetime.now(UTC)
    if auth_date > now + FUTURE_SKEW:
        raise InitDataError(InitDataErrorCode.INVALID, "auth_date is in the future")
    if now - auth_date > max_age:
        raise InitDataError(InitDataErrorCode.EXPIRED, "initData has expired")

    return WebAppInitData(
        user=_parse_user(fields.get("user")),
        auth_date=auth_date,
        query_id=fields.get("query_id"),
    )
