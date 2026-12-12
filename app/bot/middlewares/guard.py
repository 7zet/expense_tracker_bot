"""Outermost middlewares: they run before a DB session is opened."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Final

from aiogram import BaseMiddleware, Bot
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.types import Chat, TelegramObject, Update
from aiogram.types import User as TgUser
from aiogram.utils.i18n import I18n
from aiogram.utils.i18n import gettext as _
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.ai.rate_limit import BOT_SCOPE, KEY_PREFIX, Limit, RateLimiter
from app.logging import get_logger
from app.services.users import guess_language

log = get_logger(__name__)

Handler = Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]]

WINDOW_SEC: Final = 60


class PrivateChatMiddleware(BaseMiddleware):
    """The bot talks to people one to one. In a group it would register bystanders, store their
    messages and send them to the AI, so updates from groups and channels are dropped."""

    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        chat: Chat | None = data.get("event_chat")
        if chat is not None and chat.type != ChatType.PRIVATE:
            return None
        return await handler(event, data)


class ThrottleMiddleware(BaseMiddleware):
    """At most `per_minute` updates per Telegram user. The rest are dropped; the first of them
    gets one notice per window. Open when Redis is down."""

    def __init__(self, redis: Redis, per_minute: int, i18n: I18n) -> None:
        self.redis = redis
        self.limiter = RateLimiter(redis, [Limit(per_minute, WINDOW_SEC)], scope=BOT_SCOPE)
        self.i18n = i18n

    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        tg_user: TgUser | None = data.get("event_from_user")
        if tg_user is None or await self.limiter.hit_or_open(tg_user.id):
            return await handler(event, data)
        log.info("bot.throttled", tg_id=tg_user.id)
        bot: Bot | None = data.get("bot")
        if bot is not None and isinstance(event, Update):
            await self._notify(bot, event, tg_user)
        return None

    async def _notify(self, bot: Bot, update: Update, tg_user: TgUser) -> None:
        key = f"{KEY_PREFIX}:{BOT_SCOPE}:{tg_user.id}:notice"
        try:
            first = await self.redis.set(key, "1", nx=True, ex=WINDOW_SEC)
        except (RedisError, OSError):
            return
        if not first:
            return
        locale = guess_language(tg_user.language_code).value
        with self.i18n.context(), self.i18n.use_locale(locale):
            text = _("⏳ Too many messages in a short time. Please wait a minute.")
        try:
            if update.callback_query is not None:
                await bot.answer_callback_query(update.callback_query.id, text=text)
            else:
                await bot.send_message(tg_user.id, text)
        except TelegramAPIError as exc:
            log.info("throttle_notice.failed", error=type(exc).__name__)
