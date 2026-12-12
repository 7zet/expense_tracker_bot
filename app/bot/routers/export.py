"""/export (/eksport): a space's records as a CSV document."""

from __future__ import annotations

from html import escape

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.i18n import gettext as _
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import ExportCallback
from app.bot.commands import EXPORT_COMMANDS
from app.bot.keyboards.drafts import BTN_BACK
from app.bot.planning_cards import EXPORT_PERIODS
from app.bot.routers.common import edit_callback_message
from app.bot.routers.drafts import EXPECTED, explain_error
from app.domain.export import ExportPeriod
from app.models import Space, User
from app.services import ExportService, SpaceView
from app.services.errors import NotFoundError
from app.services.export import ExportTooLargeError

router = Router(name="export")

MAX_SPACES = 50


def spaces_screen(spaces: list[SpaceView]) -> tuple[str, InlineKeyboardMarkup]:
    b = InlineKeyboardBuilder()
    for view in spaces[:MAX_SPACES]:
        mark = "🗄" if view.space.is_archived else "✅" if view.is_active else "📂"
        b.button(
            text=f"{mark} {view.space.name}", callback_data=ExportCallback(space_id=view.space.id)
        )
    b.adjust(1)
    return _("📤 <b>Export to CSV</b>\n\nWhich space?"), b.as_markup()


def periods_screen(space: Space, *, with_back: bool) -> tuple[str, InlineKeyboardMarkup]:
    b = InlineKeyboardBuilder()
    for period, label in EXPORT_PERIODS.items():
        b.button(text=_(label), callback_data=ExportCallback(space_id=space.id, period=period))
    if with_back:
        b.button(text=_(BTN_BACK), callback_data=ExportCallback(space_id=0))
    b.adjust(2, 2, 1)
    text = _("📤 <b>Export to CSV</b> · {space}\n\nFor which period?").format(
        space=escape(space.name)
    )
    return text, b.as_markup()


async def first_screen(user: User, session: AsyncSession) -> tuple[str, InlineKeyboardMarkup]:
    spaces = await ExportService(session).readable_spaces(user)
    if len(spaces) == 1:
        return periods_screen(spaces[0].space, with_back=False)
    return spaces_screen(spaces)


@router.message(Command(*EXPORT_COMMANDS))
async def cmd_export(message: Message, user: User, session: AsyncSession) -> None:
    if user.active_space_id is None:
        await message.answer(_("Please send /start first to set things up."))
        return
    text, markup = await first_screen(user, session)
    await message.answer(text, reply_markup=markup)


@router.callback_query(ExportCallback.filter(F.period.is_(None)))
async def on_space(
    callback: CallbackQuery, callback_data: ExportCallback, user: User, session: AsyncSession
) -> None:
    if not callback_data.space_id:
        await edit_callback_message(callback, *await first_screen(user, session))
        await callback.answer()
        return
    spaces = await ExportService(session).readable_spaces(user)
    space = next((v.space for v in spaces if v.space.id == callback_data.space_id), None)
    if space is None:
        await explain_error(callback, NotFoundError("space"))
        return
    await edit_callback_message(callback, *periods_screen(space, with_back=len(spaces) > 1))
    await callback.answer()


@router.callback_query(ExportCallback.filter(F.period.is_not(None)))
async def on_period(
    callback: CallbackQuery, callback_data: ExportCallback, user: User, session: AsyncSession
) -> None:
    period = callback_data.period or ExportPeriod.ALL
    try:
        export = await ExportService(session).export_csv(user, callback_data.space_id, period)
    except ExportTooLargeError:
        await callback.answer(
            _("That's too many records for one file. Choose a shorter period."), show_alert=True
        )
        return
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    if not export.rows:
        await callback.answer(_("No records for this period yet."), show_alert=True)
        return
    if isinstance(callback.message, Message):
        await callback.message.answer_document(
            BufferedInputFile(export.content, filename=export.filename),
            caption=_("📤 {space} · {period} · records: {count}").format(
                space=escape(export.space.name), period=_(EXPORT_PERIODS[period]), count=export.rows
            ),
        )
    await callback.answer()
