"""/dashboard (/panel): a button that opens the Mini App (CLAUDE.md §2.7)."""

from __future__ import annotations

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo
from aiogram.utils.i18n import gettext as _

from app.bot.commands import DASHBOARD_COMMANDS
from app.config import get_settings
from app.domain.webapp import is_public_https_url

router = Router(name="dashboard")


def dashboard_keyboard(url: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=_("📊 Open the dashboard"), web_app=WebAppInfo(url=url))]
        ]
    )


@router.message(Command(*DASHBOARD_COMMANDS))
async def cmd_dashboard(message: Message) -> None:
    url = get_settings().webapp_url
    if not is_public_https_url(url):
        await message.answer(
            _(
                "📊 The dashboard is not set up on this server yet. Reports are still here: "
                "/today, /week, /month."
            )
        )
        return
    await message.answer(
        _("📊 Charts, categories and the full history of your spaces:"),
        reply_markup=dashboard_keyboard(url),
    )
