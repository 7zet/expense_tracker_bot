"""/spaces: list the user's spaces and switch the active one."""

from __future__ import annotations

from html import escape

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.i18n import gettext as _
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import SpaceAction, SpaceCallback
from app.bot.filters import TextButton
from app.bot.keyboards import BTN_SPACES
from app.bot.texts import role_label, space_type_label
from app.models import User
from app.services import SpaceService, SpaceView
from app.services.errors import NotFoundError, PermissionDeniedError, SpaceArchivedError

router = Router(name="spaces")

ACTIVE_MARK = "✅"
INACTIVE_MARK = "▫️"


def spaces_view(views: list[SpaceView]) -> tuple[str, InlineKeyboardMarkup]:
    lines = [_("📂 <b>Your spaces</b>"), ""]
    builder = InlineKeyboardBuilder()
    for view in views:
        mark = ACTIVE_MARK if view.is_active else INACTIVE_MARK
        lines.append(
            f"{mark} <b>{escape(view.space.name)}</b> · {space_type_label(view.space.type)}"
            f" · {role_label(view.role)}"
        )
        builder.button(
            text=f"{mark} {view.space.name}",
            callback_data=SpaceCallback(action=SpaceAction.ACTIVATE, space_id=view.space.id),
        )
    builder.adjust(1)
    lines += ["", _("New records go to the active space ✅. Tap a space to make it active.")]
    return "\n".join(lines), builder.as_markup()


@router.message(Command("spaces"))
@router.message(TextButton(BTN_SPACES))
async def cmd_spaces(message: Message, user: User, session: AsyncSession) -> None:
    text, markup = spaces_view(await SpaceService(session).list_for_user(user))
    await message.answer(text, reply_markup=markup)


@router.callback_query(SpaceCallback.filter(F.action == SpaceAction.ACTIVATE))
async def on_activate_space(
    callback: CallbackQuery, callback_data: SpaceCallback, user: User, session: AsyncSession
) -> None:
    service = SpaceService(session)
    if user.active_space_id == callback_data.space_id:
        await callback.answer(_("This space is already active."))
        return
    try:
        space = await service.set_active(user, callback_data.space_id)
    except (NotFoundError, SpaceArchivedError, PermissionDeniedError):
        await callback.answer(_("This space is not available."), show_alert=True)
        return
    if isinstance(callback.message, Message):
        text, markup = spaces_view(await service.list_for_user(user))
        await callback.message.edit_text(text, reply_markup=markup)
    await callback.answer(_("Active space: {name}").format(name=space.name))
