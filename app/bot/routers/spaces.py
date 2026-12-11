"""/spaces: list the user's spaces, switch the active one, change a space's base currency."""

from __future__ import annotations

from html import escape

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.utils.i18n import gettext as _
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import SpaceAction, SpaceCallback, SpaceCurrencyCallback
from app.bot.filters import TextButton
from app.bot.formatting import currency_label
from app.bot.keyboards import BTN_SPACES
from app.bot.keyboards.drafts import BTN_BACK
from app.bot.routers.common import edit_callback_message
from app.bot.texts import role_label, space_type_label
from app.domain.fx import UZS
from app.domain.money import SUPPORTED_CURRENCIES
from app.domain.permissions import Action, is_allowed
from app.models import Space, User
from app.services import SpaceService, SpaceView
from app.services.errors import (
    BaseCurrencyLockedError,
    NotFoundError,
    PermissionDeniedError,
    SpaceArchivedError,
)

router = Router(name="spaces")

ACTIVE_MARK = "✅"
INACTIVE_MARK = "▫️"
# UZS first, then alphabetical.
BASE_CURRENCIES = (UZS, *sorted(SUPPORTED_CURRENCIES - {UZS}))


def spaces_view(views: list[SpaceView]) -> tuple[str, InlineKeyboardMarkup]:
    lines = [_("📂 <b>Your spaces</b>"), ""]
    builder = InlineKeyboardBuilder()
    for view in views:
        mark = ACTIVE_MARK if view.is_active else INACTIVE_MARK
        lines.append(
            f"{mark} <b>{escape(view.space.name)}</b> · {space_type_label(view.space.type)}"
            f" · {role_label(view.role)} · {view.space.base_currency}"
        )
        builder.button(
            text=f"{mark} {view.space.name}",
            callback_data=SpaceCallback(action=SpaceAction.ACTIVATE, space_id=view.space.id),
        )
    active = next((v for v in views if v.is_active), None)
    if active is not None and is_allowed(
        active.role, Action.CHANGE_BASE_CURRENCY, active.space.type
    ):
        builder.button(
            text=_("💱 Base currency of {space}: {currency}").format(
                space=active.space.name, currency=active.space.base_currency
            ),
            callback_data=SpaceCallback(action=SpaceAction.CURRENCY, space_id=active.space.id),
        )
    builder.adjust(1)
    lines += ["", _("New records go to the active space ✅. Tap a space to make it active.")]
    return "\n".join(lines), builder.as_markup()


def currency_picker(space: Space) -> tuple[str, InlineKeyboardMarkup]:
    text = _(
        "💱 Choose the base currency of <b>{space}</b>.\n"
        "Reports and budgets of this space are kept in it; records in other currencies "
        "are converted at the CBU rate of their day."
    ).format(space=escape(space.name))
    builder = InlineKeyboardBuilder()
    for currency in BASE_CURRENCIES:
        mark = "✅ " if currency == space.base_currency else ""
        builder.button(
            text=f"{mark}{currency}",
            callback_data=SpaceCurrencyCallback(space_id=space.id, currency=currency),
        )
    builder.adjust(4)
    builder.row(back_button())
    return text, builder.as_markup()


def back_button() -> InlineKeyboardButton:
    return InlineKeyboardButton(
        text=_(BTN_BACK),
        callback_data=SpaceCallback(action=SpaceAction.LIST, space_id=0).pack(),
    )


def locked_text(space: Space, records: int) -> str:
    return _(
        "🔒 The base currency of <b>{space}</b> can't be changed any more: it already has "
        "{count} record(s). Their amounts are stored in {currency}, and switching the currency "
        "would make the totals wrong.\n\n"
        "The base currency can only be changed while a space has no records."
    ).format(space=escape(space.name), count=records, currency=currency_label(space.base_currency))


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


@router.callback_query(SpaceCallback.filter(F.action == SpaceAction.LIST))
async def on_list_spaces(callback: CallbackQuery, user: User, session: AsyncSession) -> None:
    await edit_callback_message(
        callback, *spaces_view(await SpaceService(session).list_for_user(user))
    )
    await callback.answer()


async def _currency_error(
    callback: CallbackQuery, session: AsyncSession, user: User, space_id: int, exc: Exception
) -> None:
    if isinstance(exc, BaseCurrencyLockedError):
        space, _role = await SpaceService(session).get_for_member(user, space_id)
        builder = InlineKeyboardBuilder()
        builder.row(back_button())
        await edit_callback_message(callback, locked_text(space, exc.records), builder.as_markup())
        await callback.answer()
    elif isinstance(exc, PermissionDeniedError):
        await callback.answer(
            _("🔒 Only the owner or an admin can change the base currency."), show_alert=True
        )
    else:
        await callback.answer(_("This space is not available."), show_alert=True)


_CURRENCY_ERRORS = (
    BaseCurrencyLockedError,
    PermissionDeniedError,
    NotFoundError,
    SpaceArchivedError,
)


@router.callback_query(SpaceCallback.filter(F.action == SpaceAction.CURRENCY))
async def on_currency(
    callback: CallbackQuery, callback_data: SpaceCallback, user: User, session: AsyncSession
) -> None:
    try:
        space = await SpaceService(session).check_base_currency_change(user, callback_data.space_id)
    except _CURRENCY_ERRORS as exc:
        await _currency_error(callback, session, user, callback_data.space_id, exc)
        return
    await edit_callback_message(callback, *currency_picker(space))
    await callback.answer()


@router.callback_query(SpaceCurrencyCallback.filter())
async def on_pick_currency(
    callback: CallbackQuery,
    callback_data: SpaceCurrencyCallback,
    user: User,
    session: AsyncSession,
) -> None:
    service = SpaceService(session)
    try:
        space = await service.set_base_currency(
            user, callback_data.space_id, callback_data.currency
        )
    except _CURRENCY_ERRORS as exc:
        await _currency_error(callback, session, user, callback_data.space_id, exc)
        return
    await edit_callback_message(callback, *spaces_view(await service.list_for_user(user)))
    await callback.answer(_("💱 Base currency: {currency}").format(currency=space.base_currency))
