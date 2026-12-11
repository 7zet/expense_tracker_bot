"""Best-effort messages to other users (notifications, join alerts, trip summaries).

Rules:
- each recipient gets the text rendered in *their* language;
- a failed send (the user blocked the bot, deleted the chat, flood limits...) is logged and
  skipped — it never breaks the action that triggered it;
- from handlers, sends are deferred until the DB transaction is committed (:class:`AfterCommit`),
  so nobody hears about a record that was then rolled back.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.i18n import I18n

from app.logging import get_logger
from app.models import User

log = get_logger(__name__)

Hook = Callable[[], Awaitable[Any]]
Render = Callable[[User], tuple[str, InlineKeyboardMarkup | None]]


class AfterCommit:
    """Callbacks to run once the update's transaction is committed (see DbSessionMiddleware)."""

    def __init__(self) -> None:
        self._hooks: list[Hook] = []

    def add(self, hook: Hook) -> None:
        self._hooks.append(hook)

    async def run(self) -> None:
        hooks, self._hooks = self._hooks, []
        for hook in hooks:
            try:
                await hook()
            except Exception as exc:  # a notification must never surface as an update error
                log.exception("after_commit.failed", error=str(exc))


async def defer(after_commit: AfterCommit | None, hook: Hook) -> None:
    """Run `hook` after commit; immediately when there is no middleware (direct calls, tests)."""
    if after_commit is None:
        await hook()
    else:
        after_commit.add(hook)


async def send_localized(bot: Bot, i18n: I18n, users: Iterable[User], render: Render) -> int:
    """Send one message per user in the user's language. Returns how many were delivered."""
    delivered = 0
    for user in users:
        with i18n.context(), i18n.use_locale(user.language.value):
            text, markup = render(user)
        try:
            await bot.send_message(user.tg_id, text, reply_markup=markup)
        except TelegramAPIError as exc:
            log.info("notify.failed", user_id=user.id, error=type(exc).__name__)
            continue
        delivered += 1
    return delivered
