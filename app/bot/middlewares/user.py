"""Loads (or registers) the acting user and passes it to handlers as `user`."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject
from aiogram.types import User as TgUser
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import TelegramProfile, UserService


class UserMiddleware(BaseMiddleware):
    """Needs `DbSessionMiddleware` to run first (it provides `session`)."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user: TgUser | None = data.get("event_from_user")
        session: AsyncSession | None = data.get("session")
        if tg_user is not None and not tg_user.is_bot and session is not None:
            user, created = await UserService(session).get_or_create(
                TelegramProfile(
                    tg_id=tg_user.id,
                    username=tg_user.username,
                    first_name=tg_user.first_name,
                    language_code=tg_user.language_code,
                )
            )
            data["user"] = user
            data["user_created"] = created
        return await handler(event, data)
