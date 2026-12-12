"""Regression tests of the security review: privacy masking, limits, log redaction, guards."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
from aiogram import Bot
from aiogram.types import CallbackQuery, Chat, Message, Update
from aiogram.types import User as TgUser
from aiogram.utils.i18n import I18n
from redis.exceptions import ConnectionError as RedisConnectionError

from app.ai.rate_limit import Limit, RateLimiter
from app.bank_parsers.sanitize import sanitize_user_text
from app.bot.middlewares import PrivateChatMiddleware, ThrottleMiddleware
from app.domain.amount_parser import parse_amount, parse_simple_message
from app.domain.export import safe_cell
from app.domain.money import MAX_AMOUNT, to_minor
from app.domain.privacy import clean_line, mask_full_cards
from app.logging import get_logger, redact, setup_logging
from app.services.drafts import clean_note
from app.stt.audio import ffmpeg_command

CARD = "8600123456781234"
BOT_TOKEN = "1234567890:" + "AbCdEf-_12" * 4  # synthetic


# --------------------------------------------------------------------------- card numbers
@pytest.mark.parametrize(
    "text",
    [
        CARD,
        "8600 1234 5678 1234",
        "8600-1234-5678-1234",
        "kartaga 8600 1234 5678 1234 50 ming",
        f"REF{CARD}",
        "3782 822463 10005",
    ],
)
def test_full_card_numbers_never_survive(text: str) -> None:
    masked = mask_full_cards(text)
    assert "****" in masked
    assert "1234 5678" not in masked
    assert CARD not in masked
    assert mask_full_cards(masked) == masked


@pytest.mark.parametrize(
    "text",
    ["2x5000 non", "taksi 25k", "2000 3000", "ijara 1 500 000 so'm", "998901234567", "12.12.2026"],
)
def test_ordinary_messages_are_untouched(text: str) -> None:
    assert sanitize_user_text(text) == text


def test_pasted_notification_loses_card_and_balance() -> None:
    text = "Karta *1234: 45 000 UZS Korzinka\nBalans: 1 234 567.00 UZS"
    cleaned = sanitize_user_text(text)
    assert "45 000 UZS Korzinka" in cleaned
    assert "1 234 567" not in cleaned


def test_notes_and_lines_are_masked_and_without_controls() -> None:
    assert clean_note(f"karta {CARD}\x00") == "karta ****1234"
    assert clean_line("a\x00b\n c\x07") == "ab c"


# --------------------------------------------------------------------------- amounts
def test_largest_amount_fits_bigint_after_conversion() -> None:
    dearest_rate = Decimal(20_000)  # so'm per unit; GBP is below this
    assert to_minor(MAX_AMOUNT * dearest_rate, "UZS") < 2**63


@pytest.mark.parametrize("text", ["1001 mlrd", "9" * 40, "taksi " + "9" * 60])
def test_absurd_amounts_are_not_parsed(text: str) -> None:
    assert parse_simple_message(text) is None
    assert parse_amount(text) is None


# --------------------------------------------------------------------------- CSV
@pytest.mark.parametrize("value", ["=1+1", " =1+1", "\n=1+1", "\t=1", "+1", "@SUM(A1)", "-2"])
def test_csv_formulas_are_disarmed(value: str) -> None:
    assert safe_cell(value) == "'" + value


# --------------------------------------------------------------------------- ffmpeg
def test_ffmpeg_reads_only_local_audio_containers() -> None:
    cmd = ffmpeg_command(Path("in"), Path("out.wav"))
    before_input = cmd[: cmd.index("-i")]
    assert before_input[before_input.index("-protocol_whitelist") + 1] == "file"
    formats = before_input[before_input.index("-format_whitelist") + 1].split(",")
    assert {"ogg", "mov"} <= set(formats)
    assert not {"hls", "concat", "dash"} & set(formats)


# --------------------------------------------------------------------------- logs
@pytest.mark.parametrize(
    "secret",
    [
        BOT_TOKEN,
        "AIza" + "x" * 35,
        "gsk_" + "a1" * 20,
        "postgresql+asyncpg://someone:hunter2@postgres/db",
        "Authorization: tma user=%7B%7D&hash=abc",
    ],
)
def test_redact(secret: str) -> None:
    text = redact(f"failed: {secret} end")
    assert "<" in text
    assert text.endswith(" end")
    for part in (BOT_TOKEN, "AIzaxxx", "gsk_a1", "hunter2", "hash=abc"):
        assert part not in text


@pytest.fixture
def restore_logging() -> Iterator[None]:
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.mark.usefixtures("restore_logging")
@pytest.mark.parametrize("as_json", [True, False])
def test_tracebacks_and_library_lines_are_redacted(
    as_json: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("arq.worker", "uvicorn.access"):
        logging.getLogger(name).addHandler(logging.StreamHandler())  # as arq / uvicorn do
    setup_logging("INFO", json=as_json)
    try:
        raise RuntimeError(f"GET https://api.telegram.org/bot{BOT_TOKEN}/getMe")
    except RuntimeError:
        get_logger("t").exception("boom")
        logging.getLogger("uvicorn.error").exception("boom")
    logging.getLogger("arq.worker").info("job %s", BOT_TOKEN)
    err = capsys.readouterr().err
    assert BOT_TOKEN not in err
    assert err.count("<token>") >= 3
    assert len([line for line in err.splitlines() if "job " in line]) == 1  # not twice
    if as_json:
        assert all(json.loads(line) for line in err.splitlines())


# --------------------------------------------------------------------------- bot guards
def _update(chat_type: str = "private", *, callback: bool = False) -> tuple[Update, dict[str, Any]]:
    user = TgUser(id=777, is_bot=False, first_name="Ali", language_code="en")
    chat = Chat(id=777 if chat_type == "private" else -100, type=chat_type)
    message = Message(message_id=1, date=datetime.now(UTC), chat=chat, from_user=user, text="hi")
    if callback:
        query = CallbackQuery(id="1", from_user=user, chat_instance="x", message=message)
        update = Update(update_id=1, callback_query=query)
    else:
        update = Update(update_id=1, message=message)
    bot = AsyncMock(spec=Bot)
    return update, {"event_from_user": user, "event_chat": chat, "bot": bot}


@pytest.mark.parametrize("chat_type", ["group", "supergroup", "channel"])
@pytest.mark.parametrize("callback", [False, True])
async def test_updates_outside_private_chats_are_dropped(chat_type: str, callback: bool) -> None:
    handler = AsyncMock()
    update, data = _update(chat_type, callback=callback)
    await PrivateChatMiddleware()(handler, update, data)
    handler.assert_not_awaited()
    update, data = _update(callback=callback)
    await PrivateChatMiddleware()(handler, update, data)
    handler.assert_awaited_once()


class _BrokenRedis:
    def pipeline(self, **_kwargs: Any) -> Any:
        raise RedisConnectionError("down")


class _HangingPipe:
    async def __aenter__(self) -> Any:
        await asyncio.sleep(60)

    async def __aexit__(self, *_exc: object) -> None:
        return None


class _HangingRedis:
    def pipeline(self, **_kwargs: Any) -> Any:
        return _HangingPipe()


@pytest.mark.parametrize("redis", [_BrokenRedis(), _HangingRedis()])
async def test_throttle_fails_open_without_redis(
    redis: Any, i18n: I18n, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.ai.rate_limit.THROTTLE_TIMEOUT_SEC", 0.05)
    assert await RateLimiter(redis, [Limit(1, 60)], scope="api").hit_or_open(1)
    handler = AsyncMock()
    await ThrottleMiddleware(redis, 1, i18n)(handler, *_update())
    handler.assert_awaited_once()
