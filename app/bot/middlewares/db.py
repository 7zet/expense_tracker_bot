"""Opens one AsyncSession per update, passes it to handlers as `session` and owns the
transaction: commit when the handler succeeds, rollback when it raises.

Handlers may register `after_commit` hooks (notifications to other users); they run only
after a successful commit and their failures are logged, never raised.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.notify import AfterCommit


class DbSessionMiddleware(BaseMiddleware):
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        async with self._session_factory() as session:
            data["session"] = session
            after_commit = data["after_commit"] = AfterCommit()
            try:
                result = await handler(event, data)
            except BaseException:
                await session.rollback()
                raise
            await session.commit()
        await after_commit.run()
        return result
