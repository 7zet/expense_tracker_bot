"""Keyboards used across routers."""

from __future__ import annotations

from typing import Final

from aiogram.types import InlineKeyboardMarkup, ReplyKeyboardMarkup
from aiogram.utils.i18n import gettext as _
from aiogram.utils.keyboard import InlineKeyboardBuilder, ReplyKeyboardBuilder

from app.bot.callbacks import LanguageCallback, LanguageOrigin
from app.bot.i18n import N_
from app.bot.texts import LANGUAGE_NAMES
from app.domain.enums import Language

# Reply-keyboard labels. Handlers match them in every locale (see app.bot.filters.TextButton).
BTN_SPACES: Final = N_("📂 Spaces")
BTN_SETTINGS: Final = N_("⚙️ Settings")


def main_keyboard() -> ReplyKeyboardMarkup:
    builder = ReplyKeyboardBuilder()
    builder.button(text=_(BTN_SPACES))
    builder.button(text=_(BTN_SETTINGS))
    builder.adjust(2)
    return builder.as_markup(resize_keyboard=True, is_persistent=True)


def language_keyboard(origin: LanguageOrigin) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for language in Language:
        builder.button(
            text=LANGUAGE_NAMES[language],
            callback_data=LanguageCallback(code=language, origin=origin),
        )
    builder.adjust(2)
    return builder.as_markup()
