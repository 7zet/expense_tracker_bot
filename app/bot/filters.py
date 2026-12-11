"""Custom filters."""

from __future__ import annotations

from aiogram.filters import Filter
from aiogram.types import Message
from aiogram.utils.i18n import I18n

from app.config import get_settings


class TextButton(Filter):
    """Matches a reply-keyboard button label in *any* locale.

    A user who just switched language may still tap a button of the old keyboard.
    """

    def __init__(self, msgid: str) -> None:
        self.msgid = msgid

    async def __call__(self, message: Message, i18n: I18n) -> bool:
        if message.text is None:
            return False
        labels = {i18n.gettext(self.msgid, locale=loc) for loc in i18n.available_locales}
        return message.text in labels


class IsAdmin(Filter):
    """The sender is `ADMIN_TG_ID` (ops commands). Without an admin configured nobody is."""

    async def __call__(self, message: Message) -> bool:
        admin_id = get_settings().admin_tg_id
        return (
            admin_id is not None
            and message.from_user is not None
            and (message.from_user.id == admin_id)
        )
