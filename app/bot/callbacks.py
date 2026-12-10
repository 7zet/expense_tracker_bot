"""CallbackData factories (keep each packed payload well under Telegram's 64-byte limit)."""

from __future__ import annotations

from enum import StrEnum

from aiogram.filters.callback_data import CallbackData

from app.domain.enums import Language


class LanguageOrigin(StrEnum):
    START = "start"
    SETTINGS = "settings"


class LanguageCallback(CallbackData, prefix="lang"):
    code: Language
    origin: LanguageOrigin


class SettingsAction(StrEnum):
    LANGUAGE = "language"


class SettingsCallback(CallbackData, prefix="set"):
    action: SettingsAction


class SpaceAction(StrEnum):
    ACTIVATE = "act"


class SpaceCallback(CallbackData, prefix="sp"):
    action: SpaceAction
    space_id: int
