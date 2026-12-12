"""Photos and image documents → Gemini vision → confirmation cards.

The image is downloaded into memory (`BytesIO`, never a file on disk), checked by its magic
bytes, handed to the parser and dropped right after processing; only the extracted JSON is
stored (`RawInput`). Without an LLM (no key / AI disabled) nothing is downloaded at all.
"""

from __future__ import annotations

from io import BytesIO

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import Message
from aiogram.utils.i18n import gettext as _
from aiohttp import ClientError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.parser import AIParser, ParseStatus
from app.ai.schemas import ImageInput
from app.bot.routers.common import fx_service
from app.bot.routers.input_text import send_draft_cards, simple_format_hint, status_message
from app.config import get_settings
from app.domain.images import is_allowed_image_mime, is_too_large, sniff_image_type
from app.logging import get_logger
from app.models import User
from app.services import ImageInputService
from app.services.errors import NoWritableSpaceError
from app.services.fx import FxContext

router = Router(name="input_photo")
log = get_logger(__name__)


def ai_off_text() -> str:
    return (
        _(
            "📷 Reading photos and screenshots needs the AI features, and they are switched off "
            "on this bot right now. You can type the record instead."
        )
        + "\n"
        + simple_format_hint()
    )


def not_a_payment_text() -> str:
    return (
        _(
            "🤷 I couldn't find a payment in this image. Send a payment screenshot "
            "(Click, Payme, Uzum, a bank app), a card transfer or a receipt — or just type it."
        )
        + "\n"
        + simple_format_hint()
    )


def unsupported_text() -> str:
    return _("🖼 I can read photos and images only (JPEG, PNG or WebP).")


def too_large_text(max_mb: int) -> str:
    return _("🖼 This image is too large. Please send one up to {size} MB.").format(size=max_mb)


def photo_status_message(status: ParseStatus) -> str:
    if status is ParseStatus.AI_UNAVAILABLE:
        return ai_off_text()
    if status is ParseStatus.NOT_UNDERSTOOD:
        return not_a_payment_text()
    return status_message(status)


@router.message(F.photo)
async def on_photo(
    message: Message,
    user: User,
    session: AsyncSession,
    ai_parser: AIParser,
    bot: Bot,
    fx: FxContext | None = None,
) -> None:
    photo = (message.photo or [])[-1]  # sizes are sorted ascending: the last is the largest
    await process_image(
        message, user, session, ai_parser, bot, fx, file_id=photo.file_id, size=photo.file_size
    )


@router.message(F.document)
async def on_document(
    message: Message,
    user: User,
    session: AsyncSession,
    ai_parser: AIParser,
    bot: Bot,
    fx: FxContext | None = None,
) -> None:
    document = message.document
    if document is None or not is_allowed_image_mime(document.mime_type):
        await message.answer(unsupported_text())
        return
    await process_image(
        message,
        user,
        session,
        ai_parser,
        bot,
        fx,
        file_id=document.file_id,
        size=document.file_size,
    )


class ImageDownloadError(Exception):
    """Telegram's file server could not be reached (the user may simply try again)."""


async def download_image(bot: Bot, file_id: str, max_bytes: int) -> bytes | None:
    """The file's bytes (in memory only); None if it is too large."""
    buffer = BytesIO()
    try:
        await bot.download(file_id, destination=buffer)
        data = buffer.getvalue()
        return data if len(data) <= max_bytes else None
    except TelegramBadRequest as exc:  # e.g. "file is too big" (> 20 MB)
        log.info("photo.download_failed", error=str(exc)[:200])
        return None
    except (TelegramAPIError, ClientError, TimeoutError) as exc:
        raise ImageDownloadError(type(exc).__name__) from exc
    finally:
        buffer.close()


async def process_image(
    message: Message,
    user: User,
    session: AsyncSession,
    ai_parser: AIParser,
    bot: Bot,
    fx: FxContext | None,
    *,
    file_id: str,
    size: int | None,
) -> None:
    if user.active_space_id is None:
        await message.answer(_("Please send /start first to set things up."))
        return
    if ai_parser.provider is None:
        await message.answer(ai_off_text())
        return
    settings = get_settings()
    if is_too_large(size, settings.image_max_bytes):
        log.info("photo.rejected", reason="too_large", size=size)
        await message.answer(too_large_text(settings.image_max_mb))
        return

    placeholder = await message.answer(_("🔎 Reading the image…"))
    try:
        data = await download_image(bot, file_id, settings.image_max_bytes)
    except ImageDownloadError as exc:
        log.warning("photo.download_failed", error=str(exc))
        await placeholder.edit_text(photo_status_message(ParseStatus.AI_ERROR))
        return
    if data is None:
        await placeholder.edit_text(too_large_text(settings.image_max_mb))
        return
    mime_type = sniff_image_type(data)
    if mime_type is None:
        log.info("photo.rejected", reason="type", size=len(data))
        await placeholder.edit_text(unsupported_text())
        return

    image = ImageInput(data=data, mime_type=mime_type)
    del data
    try:
        result = await ImageInputService(
            session, ai_parser, fx=fx_service(session, fx)
        ).handle_image(user, image, caption=message.caption)
    except NoWritableSpaceError:
        await placeholder.edit_text(
            _("🔒 You can only view your spaces — there is nowhere to add a record.")
        )
        return
    finally:
        del image  # the image is not kept anywhere once the model has answered
    if result.status is not ParseStatus.OK:
        await placeholder.edit_text(photo_status_message(result.status))
        return
    await send_draft_cards(message, result.drafts, user, session, fx, placeholder=placeholder)
