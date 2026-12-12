"""Picks the locale for an update: the user's stored language, else their Telegram language."""

from __future__ import annotations

from typing import Any

from aiogram.types import TelegramObject
from aiogram.types import User as TgUser
from aiogram.utils.i18n import I18nMiddleware

from app.models import User
from app.services.users import guess_language


class UserLocaleMiddleware(I18nMiddleware):
    """Needs `UserMiddleware` to run first (it provides `user`)."""

    async def get_locale(self, event: TelegramObject, data: dict[str, Any]) -> str:
        user: User | None = data.get("user")
        if user is not None:
            locale = user.language.value
        else:
            tg_user: TgUser | None = data.get("event_from_user")
            locale = guess_language(tg_user.language_code if tg_user else None).value
        if locale not in self.i18n.available_locales:
            locale = self.i18n.default_locale
        data["locale"] = locale  # for the error handler, which runs outside this middleware
        return locale
