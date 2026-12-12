"""Ruxsat tekshiruvi va har bir xabar uchun servis konteksti."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from weakref import WeakValueDictionary

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from db.database import Database
from services.users import open_context

log = logging.getLogger(__name__)


class UserMiddleware(BaseMiddleware):
    def __init__(
        self,
        db: Database,
        default_tz: str,
        allowed: frozenset[int],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self._db = db
        self._default_tz = default_tz
        self._allowed = allowed
        self._clock = clock
        self._locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: Message | CallbackQuery,
        data: dict[str, Any],
    ) -> Any:
        user = event.from_user
        if user is None or user.is_bot:
            return None
        if self._allowed and user.id not in self._allowed:
            log.warning("ruxsatsiz foydalanuvchi: %s", user.id)
            await event.answer(f"Bu shaxsiy bot. Ruxsat kerak bo'lsa, egasiga ID'ingizni bering: {user.id}")
            return None
        if isinstance(event, Message) and not (event.text or "").startswith("/"):
            # Ketma-ket yozilgan xabarlar kelish tartibida bajariladi. Buyruqlar kutmaydi.
            lock = self._locks.setdefault(user.id, asyncio.Lock())
            async with lock:
                return await self._run(handler, event, data)
        return await self._run(handler, event, data)

    async def _run(self, handler: Any, event: Any, data: dict[str, Any]) -> Any:
        user = event.from_user
        data["ctx"] = await open_context(
            self._db, user.id, self._clock(), default_tz=self._default_tz, name=user.first_name
        )
        return await handler(event, data)
