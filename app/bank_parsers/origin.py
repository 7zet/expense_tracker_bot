"""aiogram ``message.forward_origin`` → :class:`ForwardOrigin`."""

from __future__ import annotations

from datetime import UTC, datetime

from aiogram.types import (
    MessageOriginChannel,
    MessageOriginChat,
    MessageOriginHiddenUser,
    MessageOriginUser,
)

from app.bank_parsers.base import ForwardOrigin, OriginType


def _utc(moment: datetime | None) -> datetime | None:
    if moment is None:
        return None
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def _full_name(first: str | None, last: str | None) -> str | None:
    name = " ".join(part for part in (first, last) if part)
    return name or None


def origin_from_message(origin: object | None) -> ForwardOrigin | None:
    """None when the message is not forwarded (or the origin type is unknown)."""
    if isinstance(origin, MessageOriginUser):
        sender = origin.sender_user
        return ForwardOrigin(
            type=OriginType.USER,
            id=sender.id,
            name=_full_name(sender.first_name, sender.last_name),
            username=sender.username,
            is_bot=bool(sender.is_bot),
            date=_utc(origin.date),
        )
    if isinstance(origin, MessageOriginHiddenUser):
        return ForwardOrigin(
            type=OriginType.HIDDEN_USER,
            name=origin.sender_user_name or None,
            date=_utc(origin.date),
        )
    if isinstance(origin, MessageOriginChat):
        chat = origin.sender_chat
        return ForwardOrigin(
            type=OriginType.CHAT,
            id=chat.id,
            name=chat.title,
            username=chat.username,
            date=_utc(origin.date),
        )
    if isinstance(origin, MessageOriginChannel):
        chat = origin.chat
        return ForwardOrigin(
            type=OriginType.CHANNEL,
            id=chat.id,
            name=chat.title,
            username=chat.username,
            date=_utc(origin.date),
        )
    return None
