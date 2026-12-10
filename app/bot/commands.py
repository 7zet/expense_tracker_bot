"""Bot menu commands, registered once per supported language."""

from __future__ import annotations

from typing import Final

from aiogram import Bot
from aiogram.types import BotCommand, BotCommandScopeDefault
from aiogram.utils.i18n import I18n

from app.bot.i18n import N_
from app.domain.enums import DEFAULT_LANGUAGE, Language

COMMANDS: Final[tuple[tuple[str, str], ...]] = (
    ("start", N_("Main menu")),
    ("spaces", N_("My spaces")),
    ("settings", N_("Settings")),
)


def build_commands(i18n: I18n, language: Language) -> list[BotCommand]:
    return [
        BotCommand(command=command, description=i18n.gettext(description, locale=language.value))
        for command, description in COMMANDS
    ]


async def set_bot_commands(bot: Bot, i18n: I18n) -> list[str]:
    """Register commands per language plus a default set (for clients in other languages).

    Returns the list of language codes registered ("" = default).
    """
    registered: list[str] = []
    for language in Language:
        await bot.set_my_commands(
            build_commands(i18n, language),
            scope=BotCommandScopeDefault(),
            language_code=language.value,
        )
        registered.append(language.value)
    default = build_commands(i18n, DEFAULT_LANGUAGE)
    await bot.set_my_commands(default, scope=BotCommandScopeDefault())
    registered.append("")
    return registered
