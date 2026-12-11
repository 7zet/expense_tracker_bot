"""Sending confirmation cards — from a handler (reply to a `Message`) or from a worker (only a
`Bot` and the chat/message ids of a placeholder).

Both paths render cards with the same builders (`draft_card`, `draft_keyboard`) in the active
i18n locale; the caller sets the locale (handlers: middleware; workers: `i18n.use_locale`).
"""

from __future__ import annotations

from typing import Protocol

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardMarkup, Message
from aiogram.utils.i18n import gettext as _
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.cards import draft_card
from app.bot.keyboards.drafts import draft_keyboard
from app.logging import get_logger
from app.models import User
from app.services import DraftService, DraftView
from app.services.drafts import user_tz, utcnow
from app.services.fx import FxContext

log = get_logger(__name__)


class CardTarget(Protocol):
    """Where cards go. Both methods return (chat_id, message_id) of the message shown."""

    @property
    def has_placeholder(self) -> bool: ...

    async def send(self, text: str, markup: InlineKeyboardMarkup | None) -> tuple[int, int]: ...

    async def replace_placeholder(
        self, text: str, markup: InlineKeyboardMarkup | None
    ) -> tuple[int, int]: ...


class MessageTarget:
    """Replies to the user's message; an optional placeholder ("reading…") is edited."""

    def __init__(self, message: Message, placeholder: Message | None = None) -> None:
        self.message = message
        self.placeholder = placeholder

    @property
    def has_placeholder(self) -> bool:
        return self.placeholder is not None

    async def send(self, text: str, markup: InlineKeyboardMarkup | None) -> tuple[int, int]:
        sent = await self.message.answer(text, reply_markup=markup)
        return sent.chat.id, sent.message_id

    async def replace_placeholder(
        self, text: str, markup: InlineKeyboardMarkup | None
    ) -> tuple[int, int]:
        placeholder = self.placeholder
        if placeholder is None:
            return await self.send(text, markup)
        self.placeholder = None
        await placeholder.edit_text(text, reply_markup=markup)
        return placeholder.chat.id, placeholder.message_id


class BotTarget:
    """Worker side: edits the placeholder by id; if it is gone, sends a new message instead."""

    def __init__(self, bot: Bot, chat_id: int, placeholder_id: int | None = None) -> None:
        self.bot = bot
        self.chat_id = chat_id
        self.placeholder_id = placeholder_id

    @property
    def has_placeholder(self) -> bool:
        return self.placeholder_id is not None

    async def send(self, text: str, markup: InlineKeyboardMarkup | None) -> tuple[int, int]:
        sent = await self.bot.send_message(self.chat_id, text, reply_markup=markup)
        return sent.chat.id, sent.message_id

    async def replace_placeholder(
        self, text: str, markup: InlineKeyboardMarkup | None
    ) -> tuple[int, int]:
        message_id = self.placeholder_id
        if message_id is None:
            return await self.send(text, markup)
        self.placeholder_id = None
        try:
            await self.bot.edit_message_text(
                text=text, chat_id=self.chat_id, message_id=message_id, reply_markup=markup
            )
        except TelegramBadRequest as exc:  # the user deleted the placeholder, etc.
            log.info("delivery.placeholder_lost", error=str(exc)[:200])
            return await self.send(text, markup)
        return self.chat_id, message_id


async def deliver_draft_cards(
    target: CardTarget,
    views: list[DraftView],
    user: User,
    session: AsyncSession,
    fx: FxContext | None,
    *,
    header: bool = True,
) -> None:
    """One confirmation card per draft. A placeholder becomes the first message shown (the
    "found N records" header when there are several cards, else the card itself).
    `header=False` skips that header (the caller has already said what follows)."""
    # Not via app.bot.routers.common: importing the routers package from here would be circular.
    language, tz, now = user.language, user_tz(user), utcnow()
    drafts = DraftService(session, fx=fx.service(session) if fx is not None else None)
    pending = list(views)
    if header and len(pending) > 1:
        title = _("I found {count} records — please confirm each one:").format(count=len(pending))
        if target.has_placeholder:
            await target.replace_placeholder(title, None)
        else:
            await target.send(title, None)
    for index, view in enumerate(pending):
        text = draft_card(view, language, tz, now)
        markup = draft_keyboard(view.id)
        if index == 0 and target.has_placeholder:
            chat_id, message_id = await target.replace_placeholder(text, markup)
        else:
            chat_id, message_id = await target.send(text, markup)
        await drafts.attach_message(view.draft, chat_id=chat_id, message_id=message_id)
