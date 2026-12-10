"""/today /week /month (and Uzbek aliases /bugun /hafta /oy) for the active space."""

from __future__ import annotations

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message
from aiogram.utils.i18n import gettext as _
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.cards import report_text
from app.bot.commands import REPORT_COMMANDS
from app.domain.periods import Period
from app.models import User
from app.services import ReportService
from app.services.drafts import user_tz
from app.services.errors import NotFoundError

router = Router(name="reports")


async def send_report(message: Message, user: User, session: AsyncSession, period: Period) -> None:
    try:
        report = await ReportService(session).build(user, period)
    except NotFoundError:
        await message.answer(_("Please send /start first to set things up."))
        return
    await message.answer(report_text(report, user.language, user_tz(user)))


@router.message(Command(*REPORT_COMMANDS[Period.TODAY]))
async def cmd_today(message: Message, user: User, session: AsyncSession) -> None:
    await send_report(message, user, session, Period.TODAY)


@router.message(Command(*REPORT_COMMANDS[Period.WEEK]))
async def cmd_week(message: Message, user: User, session: AsyncSession) -> None:
    await send_report(message, user, session, Period.WEEK)


@router.message(Command(*REPORT_COMMANDS[Period.MONTH]))
async def cmd_month(message: Message, user: User, session: AsyncSession) -> None:
    await send_report(message, user, session, Period.MONTH)
