"""/kurs (/rates): today's CBU rates of the main currencies with the change since the last day."""

from __future__ import annotations

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message
from aiogram.utils.i18n import gettext as _
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.cards import rates_text
from app.bot.commands import RATES_COMMANDS
from app.domain.fx import MAIN_CURRENCIES
from app.services.fx import FxContext

router = Router(name="rates")


@router.message(Command(*RATES_COMMANDS))
async def cmd_rates(message: Message, session: AsyncSession, fx: FxContext | None = None) -> None:
    if fx is None:
        await message.answer(
            _("😕 Exchange rates are not available right now. Please try again later.")
        )
        return
    rows = await fx.service(session).overview(MAIN_CURRENCIES)
    await message.answer(rates_text(rows))
