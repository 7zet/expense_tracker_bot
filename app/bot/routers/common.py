"""Small helpers shared by routers."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import Language
from app.models import User
from app.services.drafts import user_tz, utcnow
from app.services.fx import FxContext, FxService


def fx_service(session: AsyncSession, fx: FxContext | None) -> FxService | None:
    """The per-update FX service; None when the dispatcher has no FX context (some tests)."""
    return fx.service(session) if fx is not None else None


def card_context(user: User) -> tuple[Language, ZoneInfo, datetime]:
    """(language, time zone, now) — what every card renderer needs."""
    return user.language, user_tz(user), utcnow()


async def edit_callback_message(
    callback: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None
) -> None:
    if isinstance(callback.message, Message):
        try:
            await callback.message.edit_text(text, reply_markup=markup)
        except TelegramBadRequest as exc:
            if "message is not modified" not in str(exc):
                raise
