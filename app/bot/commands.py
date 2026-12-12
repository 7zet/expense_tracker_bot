"""Bot menu commands, registered once per supported language.

Report and rate commands have an English name and an Uzbek alias (CLAUDE.md §2.5, §2.6). Both
always work; the menu shows the alias of the menu's language.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import Final

from aiogram import Bot
from aiogram.types import (
    BotCommand,
    BotCommandScopeDefault,
    MenuButtonDefault,
    MenuButtonWebApp,
    WebAppInfo,
)
from aiogram.utils.i18n import I18n

from app.bot.i18n import N_
from app.domain.enums import DEFAULT_LANGUAGE, Language
from app.domain.periods import Period
from app.domain.webapp import is_public_https_url

COMMANDS: Final[tuple[tuple[str, str], ...]] = (
    ("start", N_("Main menu")),
    ("today", N_("Today's report")),
    ("week", N_("This week's report")),
    ("month", N_("This month's report")),
    ("last", N_("Last 10 records")),
    ("budget", N_("Monthly budgets")),
    ("recurring", N_("Recurring records")),
    ("export", N_("Export records to CSV")),
    ("dashboard", N_("Dashboard: charts and history")),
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
            {
                "today": "bugun",
                "week": "hafta",
                "month": "oy",
                "rates": "kurs",
                "dashboard": "panel",
                "budget": "byudjet",
                "recurring": "takroriy",
                "export": "eksport",
            }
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

# Every name the Mini App command answers to.
DASHBOARD_COMMANDS: Final = ("dashboard", "panel")

# Every name the planning commands answer to.
BUDGET_COMMANDS: Final = ("budget", "byudjet")
RECURRING_COMMANDS: Final = ("recurring", "takroriy")
EXPORT_COMMANDS: Final = ("export", "eksport")
# Not in the menu (too easy to tap by accident); /privacy and /settings point to it.
DELETE_ME_COMMAND: Final = "delete_me"

# Label of the chat menu button that opens the Mini App (one global button: default language).
MENU_BUTTON_TEXT: Final = N_("Dashboard")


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


async def set_menu_button(bot: Bot, i18n: I18n, webapp_url: str) -> bool:
    """Point the chat menu button at the Mini App; reset it when the URL can't be opened.

    Telegram opens Mini Apps only from a public HTTPS URL. Returns True when the button was set.
    """
    if not is_public_https_url(webapp_url):
        await bot.set_chat_menu_button(menu_button=MenuButtonDefault())
        return False
    text = i18n.gettext(MENU_BUTTON_TEXT, locale=DEFAULT_LANGUAGE.value)
    await bot.set_chat_menu_button(
        menu_button=MenuButtonWebApp(text=text, web_app=WebAppInfo(url=webapp_url))
    )
    return True
