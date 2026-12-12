"""Global error handler, admin alerts, graceful shutdown."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NoReturn
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import Bot, Dispatcher, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import AnswerCallbackQuery, SendMessage
from aiogram.types import CallbackQuery, Message, Update
from aiogram.utils.i18n import I18n
from redis.exceptions import RedisError
from sqlalchemy.exc import IntegrityError

from app.bot.errors import (
    ErrorReporter,
    IgnoreStaleCallbackAnswers,
    error_location,
    on_error,
    safe_message,
)
from app.bot.middlewares import UserLocaleMiddleware
from app.shutdown import close_all
from app.workers import jobs, stt
from app.workers.common import SHUTDOWN_WAIT_SEC, close_worker_resources

ADMIN = 777
FROM = {"id": 5, "is_bot": False, "first_name": "Ali", "language_code": "en"}
CHAT = {"id": 5, "type": "private"}


def update_for(text: str) -> Update:
    return Update.model_validate(
        {
            "update_id": 1,
            "message": {
                "message_id": 1,
                "date": 0,
                "chat": CHAT,
                "from": FROM,
                "text": text,
                "entities": [{"type": "bot_command", "offset": 0, "length": len(text)}],
            },
        }
    )


def callback_update() -> Update:
    return Update.model_validate(
        {"update_id": 2, "callback_query": {"id": "q", "from": FROM, "chat_instance": "c"}}
    )


def dispatcher(i18n: I18n, reporter: ErrorReporter) -> Dispatcher:
    router = Router()

    @router.message(Command("boom"))
    async def boom(message: Message) -> NoReturn:
        raise RuntimeError(f"secret text {message.text}")

    @router.message(Command("blocked"))
    async def blocked(message: Message) -> NoReturn:
        raise TelegramForbiddenError(SendMessage(chat_id=5, text="x"), "bot was blocked")

    @router.callback_query()
    async def tap(callback: CallbackQuery) -> NoReturn:
        raise RuntimeError("tap failed")

    dp = Dispatcher(storage=MemoryStorage(), error_reporter=reporter)
    dp.update.outer_middleware(UserLocaleMiddleware(i18n))
    dp.errors.register(on_error)
    dp.include_router(router)
    return dp


def make_bot() -> MagicMock:
    bot = MagicMock(spec=Bot)
    bot.id = 42
    bot.send_message = AsyncMock()
    bot.answer_callback_query = AsyncMock()
    return bot


async def test_error_is_answered_in_the_users_language_and_reported_once(i18n: I18n) -> None:
    bot = make_bot()
    dp = dispatcher(i18n, ErrorReporter(ADMIN))

    await dp.feed_update(bot, update_for("/boom"))
    to_user, to_admin = bot.send_message.await_args_list
    assert to_user.args[0] == 5
    assert "Something went wrong" in to_user.args[1]
    assert to_admin.args[0] == ADMIN
    assert "RuntimeError" in to_admin.args[1]
    assert "message update #1" in to_admin.args[1]
    assert to_admin.kwargs["parse_mode"] is None

    await dp.feed_update(bot, update_for("/boom"))  # the same error: the user is told, admin not
    assert [c.args[0] for c in bot.send_message.await_args_list] == [5, ADMIN, 5]


async def test_callback_error_uses_an_alert(i18n: I18n) -> None:
    bot = make_bot()
    await dispatcher(i18n, ErrorReporter(None)).feed_update(bot, callback_update())
    assert bot.answer_callback_query.await_args.args == ("q",)
    assert bot.answer_callback_query.await_args.kwargs["show_alert"] is True
    bot.send_message.assert_not_awaited()  # no admin configured


async def test_blocked_bot_is_not_an_incident(i18n: I18n) -> None:
    bot = make_bot()
    await dispatcher(i18n, ErrorReporter(ADMIN)).feed_update(bot, update_for("/blocked"))
    bot.send_message.assert_not_awaited()


async def test_failing_apology_still_alerts(i18n: I18n) -> None:
    bot = make_bot()
    sent: list[int] = []

    async def send(chat_id: int, text: str, **_: Any) -> None:
        if chat_id == 5:
            raise TelegramBadRequest(SendMessage(chat_id=5, text=text), "chat not found")
        sent.append(chat_id)

    bot.send_message = AsyncMock(side_effect=send)
    await dispatcher(i18n, ErrorReporter(ADMIN)).feed_update(bot, update_for("/boom"))
    assert sent == [ADMIN]


async def test_alert_dedup_window_and_redis() -> None:
    now = 0.0
    bot = make_bot()
    reporter = ErrorReporter(ADMIN, dedup_sec=60, clock=lambda: now)
    assert await reporter.report(bot, ValueError("a"), context="x")
    assert not await reporter.report(bot, ValueError("b"), context="x")
    assert await reporter.report(bot, KeyError("a"), context="x")  # another type
    now = 61
    assert await reporter.report(bot, ValueError("a"), context="x")

    redis = SimpleNamespace(set=AsyncMock(side_effect=[True, None, RedisError()]))
    reporter = ErrorReporter(ADMIN, redis)
    results = [await reporter.report(bot, ValueError("a"), context="x") for _ in range(3)]
    assert results == [True, False, True]  # Redis down → in-memory fallback
    assert redis.set.await_args.kwargs == {"nx": True, "ex": 3600}


def test_alert_text_has_no_secrets_or_user_data() -> None:
    token = "1234567890:" + "A" * 35
    assert safe_message(RuntimeError(f"GET /bot{token}/x\nsecond line")) == "GET /bot<token>/x"
    db_error = IntegrityError("INSERT … 'private note'", {"note": "private"}, ValueError("dup"))
    assert safe_message(db_error) == "database error (ValueError)"
    assert error_location(ValueError()) == "unknown"
    with pytest.raises(OSError, match="missing") as caught:
        Path("/definitely/missing").read_text(encoding="utf-8")
    assert ":" in error_location(caught.value)


async def test_stale_callback_answer_does_not_fail_the_handler() -> None:
    middleware = IgnoreStaleCallbackAnswers()
    answer = AnswerCallbackQuery(callback_query_id="q")
    stale = AsyncMock(side_effect=TelegramBadRequest(answer, "query is too old and timeout"))
    assert await middleware(stale, make_bot(), answer) is True  # type: ignore[comparison-overlap]
    message = SendMessage(chat_id=1, text="x")
    other = AsyncMock(side_effect=TelegramBadRequest(message, "chat not found"))
    with pytest.raises(TelegramBadRequest):
        await middleware(other, make_bot(), message)


# --------------------------------------------------------------------------- shutdown
async def test_close_all_continues_after_failures() -> None:
    order: list[str] = []

    def closer(name: str, exc: Exception | None = None) -> Any:
        async def close() -> None:
            order.append(name)
            if exc:
                raise exc

        return close

    async def hang() -> None:
        await asyncio.sleep(10)

    failed = await close_all(
        ("a", closer("a", OSError())),
        ("none", None),
        ("slow", hang),
        ("b", closer("b")),
        timeout_sec=0.01,
    )
    assert order == ["a", "b"]
    assert failed == ["a", "slow"]


async def test_worker_shutdown_closes_everything() -> None:
    http, bot, engine = AsyncMock(), MagicMock(), AsyncMock()
    bot.session.close = AsyncMock()
    await jobs.on_shutdown({"http": http, "bot": bot, "engine": engine})
    http.aclose.assert_awaited_once()
    bot.session.close.assert_awaited_once()
    engine.dispose.assert_awaited_once()
    await close_worker_resources({})  # startup failed early: nothing to close
    assert jobs.WorkerSettings.job_completion_wait == SHUTDOWN_WAIT_SEC
    assert stt.WorkerSettings.job_completion_wait == SHUTDOWN_WAIT_SEC


async def test_stt_worker_removes_leftover_audio(tmp_path: Path) -> None:
    (tmp_path / f"{stt.TMP_PREFIX}abc").mkdir()
    (tmp_path / f"{stt.TMP_PREFIX}abc" / "input").write_bytes(b"x")
    (tmp_path / "someone-else").mkdir()
    await stt.on_shutdown({"tmp_root": tmp_path})
    assert [p.name for p in tmp_path.iterdir()] == ["someone-else"]


def test_recurring_cron_is_registered() -> None:
    [cron] = [
        c for c in jobs.WorkerSettings.cron_jobs if c.coroutine is jobs.create_recurring_drafts
    ]
    assert cron.minute == {1, 16, 31, 46}
    assert cron.run_at_startup
    assert cron.unique
