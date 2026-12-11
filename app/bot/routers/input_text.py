"""Free text → parser → one confirmation card per transaction. Registered last (catch-all)."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.types import Message
from aiogram.utils.i18n import gettext as _
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.parser import AIParser, ParseStatus
from app.bot.delivery import MessageTarget, deliver_draft_cards
from app.bot.routers.common import fx_service
from app.models import User
from app.services import DraftView, TextInputService
from app.services.errors import NoWritableSpaceError
from app.services.fx import FxContext

router = Router(name="input_text")


def simple_format_hint() -> str:
    return _(
        "Send it in a simple format: <i>what</i> + <i>amount</i>, for example:\n"
        "<i>taksi 25k</i> · <i>obed 45 ming</i> · <i>kofe 3$</i> · <i>1.5 mln oylik</i>"
    )


def status_message(status: ParseStatus) -> str:
    if status is ParseStatus.AI_UNAVAILABLE:
        return _("🤔 I can only read simple messages right now.") + "\n" + simple_format_hint()
    if status is ParseStatus.RATE_LIMITED:
        return (
            _("⏳ You're sending messages faster than my AI can keep up. Wait a minute, please.")
            + "\n"
            + simple_format_hint()
        )
    if status is ParseStatus.AI_ERROR:
        return _("⚠️ My AI helper is not available at the moment.") + "\n" + simple_format_hint()
    return (
        _("🤷 I couldn't find an expense or income in that message.") + "\n" + simple_format_hint()
    )


@router.message(F.text, ~F.text.startswith("/"))
async def on_text(
    message: Message,
    user: User,
    session: AsyncSession,
    ai_parser: AIParser,
    fx: FxContext | None = None,
) -> None:
    if user.active_space_id is None:
        await message.answer(_("Please send /start first to set things up."))
        return
    text = message.text or ""
    try:
        result = await TextInputService(session, ai_parser, fx=fx_service(session, fx)).handle(
            user, text
        )
    except NoWritableSpaceError:
        await message.answer(
            _("🔒 You can only view your spaces — there is nowhere to add a record.")
        )
        return
    if result.status is not ParseStatus.OK:
        await message.answer(status_message(result.status))
        return

    await send_draft_cards(message, result.drafts, user, session, fx)


async def send_draft_cards(
    message: Message,
    views: list[DraftView],
    user: User,
    session: AsyncSession,
    fx: FxContext | None,
    *,
    placeholder: Message | None = None,
) -> None:
    """One confirmation card per draft. A `placeholder` ("reading…") becomes the first message."""
    await deliver_draft_cards(MessageTarget(message, placeholder), views, user, session, fx)
