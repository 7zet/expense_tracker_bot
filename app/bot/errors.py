"""Last-resort error handling for updates.

An exception nobody handled is: logged with the traceback, answered with a short friendly
message in the user's language, and reported to ADMIN_TG_ID (plain English). The same error
(type + place) is reported at most once per ALERT_DEDUP_SEC, so a broken feature doesn't flood
the admin. The alert never contains message texts or SQL parameters.

`DbSessionMiddleware` has already rolled the update's transaction back at this point.
"""

from __future__ import annotations

import hashlib
import re
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final

from aiogram import Bot
from aiogram.client.session.middlewares.base import (
    BaseRequestMiddleware,
    NextRequestMiddlewareType,
)
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError
from aiogram.methods import AnswerCallbackQuery, TelegramMethod
from aiogram.methods.base import Response, TelegramType
from aiogram.types import ErrorEvent, Update
from aiogram.utils.i18n import I18n
from aiogram.utils.i18n import gettext as _
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from app.config import APP_SLUG
from app.logging import get_logger

log = get_logger(__name__)

ALERT_DEDUP_SEC: Final = 3600
KEY_PREFIX: Final = f"{APP_SLUG}:erralert"
MAX_MESSAGE: Final = 300
_APP_DIR: Final = Path(__file__).resolve().parents[1]
_BOT_TOKEN: Final = re.compile(r"\d{6,}:[A-Za-z0-9_-]{30,}")


def error_location(exc: BaseException) -> str:
    """'app/bot/routers/drafts.py:163 in on_save' — the innermost frame of our own code."""
    frames = traceback.extract_tb(exc.__traceback__)
    if not frames:
        return "unknown"
    own = [f for f in frames if Path(f.filename).is_relative_to(_APP_DIR)]
    frame = (own or frames)[-1]
    path = Path(frame.filename)
    name = str(path.relative_to(_APP_DIR.parent)) if own else path.name
    return f"{name}:{frame.lineno} in {frame.name}"


def safe_message(exc: BaseException) -> str:
    """First line of the error, shortened and without secrets. Database errors carry SQL and
    user data, so only the driver's error class is shown."""
    if isinstance(exc, SQLAlchemyError):
        orig = getattr(exc, "orig", None)
        return f"database error ({type(orig).__name__})" if orig else "database error"
    first_line = next(iter(str(exc).splitlines()), "")
    return _BOT_TOKEN.sub("<token>", first_line)[:MAX_MESSAGE]


class ErrorReporter:
    """Deduplicated admin alerts. Redis shares the markers between restarts; without it (or
    when it is down) an in-memory table is used."""

    def __init__(
        self,
        admin_id: int | None,
        redis: Any = None,
        *,
        dedup_sec: int = ALERT_DEDUP_SEC,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.admin_id = admin_id
        self.redis = redis
        self.dedup_sec = dedup_sec
        self._clock = clock
        self._sent: dict[str, float] = {}

    async def _first_time(self, signature: str) -> bool:
        key = f"{KEY_PREFIX}:{hashlib.sha256(signature.encode()).hexdigest()[:24]}"
        if self.redis is not None:
            try:
                return bool(await self.redis.set(key, "1", nx=True, ex=self.dedup_sec))
            except (RedisError, OSError):
                log.warning("error_alert.redis_failed")
        now = self._clock()
        self._sent = {k: t for k, t in self._sent.items() if now - t < self.dedup_sec}
        if key in self._sent:
            return False
        self._sent[key] = now
        return True

    async def report(self, bot: Bot, exc: BaseException, *, context: str) -> bool:
        """Alert the admin. True if a message was sent."""
        if self.admin_id is None:
            return False
        where = error_location(exc)
        if not await self._first_time(f"{type(exc).__name__}@{where}"):
            return False
        text = (
            f"🐞 Unexpected error: {type(exc).__name__}\n"
            f"{safe_message(exc)}\n"
            f"Where: {where}\n"
            f"Context: {context}\n"
            f"The same error is muted for {self.dedup_sec // 60} min; see the logs."
        )
        try:
            await bot.send_message(self.admin_id, text, parse_mode=None)
        except TelegramAPIError as send_exc:
            log.error("error_alert.failed", error=type(send_exc).__name__)
            return False
        return True


def error_text() -> str:
    return _(
        "😔 Something went wrong on my side and the action was not completed. "
        "Please try again in a moment."
    )


async def _apologize(bot: Bot, update: Update, text: str) -> None:
    try:
        if update.callback_query is not None:
            await bot.answer_callback_query(update.callback_query.id, text=text, show_alert=True)
        elif (message := update.message or update.edited_message) is not None:
            await bot.send_message(message.chat.id, text)
    except TelegramAPIError as exc:
        log.info("error_reply.failed", error=type(exc).__name__)


async def on_error(
    event: ErrorEvent,
    bot: Bot,
    i18n: I18n | None = None,
    locale: str | None = None,
    error_reporter: ErrorReporter | None = None,
) -> bool:
    """Registered on the dispatcher. `i18n` and `locale` were put into the update's data by
    UserLocaleMiddleware; the user object itself is not usable after the rollback."""
    exc, update = event.exception, event.update
    if isinstance(exc, TelegramForbiddenError):
        log.info("update.forbidden", update_id=update.update_id)  # the user blocked the bot
        return True
    kind = update.event_type
    log.error("update.failed", update_id=update.update_id, update_type=kind, exc_info=exc)
    if i18n is not None:
        with i18n.context(), i18n.use_locale(locale or i18n.default_locale):
            text = error_text()
        await _apologize(bot, update, text)
    if error_reporter is not None:
        await error_reporter.report(bot, exc, context=f"{kind} update #{update.update_id}")
    return True


class IgnoreStaleCallbackAnswers(BaseRequestMiddleware):
    """`answerCallbackQuery` fails when the tap is too old (the bot was down or slow). The
    answer is cosmetic: it must not fail the handler and roll its work back."""

    async def __call__(
        self,
        make_request: NextRequestMiddlewareType[TelegramType],
        bot: Bot,
        method: TelegramMethod[TelegramType],
    ) -> Response[TelegramType]:
        try:
            return await make_request(bot, method)
        except TelegramBadRequest as exc:
            if not isinstance(method, AnswerCallbackQuery) or "query is too old" not in str(exc):
                raise
            log.info("callback.answer_too_late")
            return True  # type: ignore[return-value]
