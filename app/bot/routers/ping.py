"""Liveness check for the bot. Also proves the DB session middleware works."""

from __future__ import annotations

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message
from aiogram.utils.i18n import gettext as _
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

router = Router(name="ping")


@router.message(Command("ping"))
async def ping(message: Message, session: AsyncSession) -> None:
    await session.execute(text("SELECT 1"))
    await message.answer(_("pong 🏓"))
