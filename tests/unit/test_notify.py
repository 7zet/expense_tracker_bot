"""Best-effort notifications: localized rendering, send failures, after-commit hooks."""

from __future__ import annotations

from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.exceptions import TelegramForbiddenError
from aiogram.methods import SendMessage
from aiogram.utils.i18n import I18n
from aiogram.utils.i18n import gettext as _

from app.bot.notify import AfterCommit, defer, send_localized
from app.domain.enums import Language
from app.models import User
from app.workers import jobs


def _user(user_id: int, language: Language) -> SimpleNamespace:
    return SimpleNamespace(id=user_id, tg_id=1000 + user_id, language=language)


async def test_send_localized_uses_each_users_language_and_skips_failures(i18n: I18n) -> None:
    bot = MagicMock()
    forbidden = TelegramForbiddenError(
        method=SendMessage(chat_id=1, text="x"), message="bot was blocked by the user"
    )
    bot.send_message = AsyncMock(side_effect=[None, forbidden, None])
    users = cast(
        "list[User]", [_user(1, Language.UZ), _user(2, Language.EN), _user(3, Language.EN)]
    )

    delivered = await send_localized(bot, i18n, users, lambda user: (_("✅ Updated."), None))

    assert delivered == 2
    texts = [c.args[1] for c in bot.send_message.await_args_list]
    assert texts == ["✅ Yangilandi.", "✅ Updated.", "✅ Updated."]
    assert [c.args[0] for c in bot.send_message.await_args_list] == [1001, 1002, 1003]


async def test_after_commit_runs_hooks_once_and_swallows_errors() -> None:
    calls: list[str] = []
    hooks = AfterCommit()

    async def ok() -> None:
        calls.append("ok")

    async def boom() -> None:
        raise RuntimeError("telegram is down")

    await defer(hooks, boom)
    await defer(hooks, ok)
    assert calls == []  # deferred until commit
    await hooks.run()
    await hooks.run()
    assert calls == ["ok"]


async def test_defer_without_middleware_runs_now() -> None:
    hook = AsyncMock()
    await defer(None, hook)
    hook.assert_awaited_once()


def test_jobs_worker_has_trip_cron() -> None:
    assert jobs.archive_finished_trips in jobs.WorkerSettings.functions
    [cron] = [
        c for c in jobs.WorkerSettings.cron_jobs if c.coroutine is jobs.archive_finished_trips
    ]
    assert cron.run_at_startup
    assert cron.unique


async def test_trip_summary_skipped_without_bot() -> None:
    summary = SimpleNamespace(space=SimpleNamespace(id=1), members=[])
    assert await jobs.send_trip_summary({"bot": None}, summary) == 0  # type: ignore[arg-type]


@pytest.mark.parametrize("language", list(Language))
def test_language_values_are_locales(i18n: I18n, language: Language) -> None:
    assert language.value in i18n.available_locales
