"""Bot menu commands, registered once per supported language.

Report and rate commands have an English name and an Uzbek alias (CLAUDE.md §2.5, §2.6). Both
always work; the menu shows the alias of the menu's language.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import Final

from aiogram import Bot
from aiogram.types import BotCommand, BotCommandScopeDefault
from aiogram.utils.i18n import I18n

from app.bot.i18n import N_
from app.domain.enums import DEFAULT_LANGUAGE, Language
from app.domain.periods import Period

COMMANDS: Final[tuple[tuple[str, str], ...]] = (
    ("start", N_("Main menu")),
    ("today", N_("Today's report")),
    ("week", N_("This week's report")),
    ("month", N_("This month's report")),
    ("last", N_("Last 10 records")),
    ("rates", N_("Exchange rates (CBU)")),
    ("spaces", N_("My spaces")),
    ("newspace", N_("New shared space")),
    ("howto_forward", N_("How to forward card notifications")),
    ("settings", N_("Settings")),
    ("privacy", N_("Privacy: what is stored and shared")),
)

# Per-language command names shown in the menu (English name → localized alias).
ALIASES: Final = MappingProxyType(
    {
        Language.UZ: MappingProxyType(
            {"today": "bugun", "week": "hafta", "month": "oy", "rates": "kurs"}
        ),
        Language.EN: MappingProxyType({}),
    }
)

# Every name a report command answers to.
REPORT_COMMANDS: Final = MappingProxyType(
    {
        Period.TODAY: ("today", "bugun"),
        Period.WEEK: ("week", "hafta"),
        Period.MONTH: ("month", "oy"),
    }
)


# Every name the exchange-rate command answers to.
RATES_COMMANDS: Final = ("rates", "kurs")


def command_name(command: str, language: Language) -> str:
    return ALIASES[language].get(command, command)


def build_commands(i18n: I18n, language: Language) -> list[BotCommand]:
    return [
        BotCommand(
            command=command_name(command, language),
            description=i18n.gettext(description, locale=language.value),
        )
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
