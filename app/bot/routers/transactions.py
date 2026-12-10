"""/last: the 10 most recent records of the active space, with edit and delete."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.i18n import gettext as _
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import TxAction, TxCallback, TxCategoryCallback
from app.bot.cards import recent_list, transaction_card
from app.bot.keyboards.drafts import delete_confirm_keyboard, recent_keyboard, tx_category_picker
from app.bot.routers.common import card_context, edit_callback_message
from app.bot.routers.drafts import EXPECTED, explain_error, start_edit, tx_markup
from app.bot.states import EditField, EditTarget
from app.models import User
from app.services import SpaceService, TransactionService

router = Router(name="transactions")


async def recent_view(user: User, session: AsyncSession) -> tuple[str, InlineKeyboardMarkup] | None:
    if user.active_space_id is None:
        return None
    space = await SpaceService(session).get_active(user)
    if space is None:
        return None
    views = await TransactionService(session).list_recent(user, space.id)
    return recent_list(views, space, *card_context(user)), recent_keyboard(views)


@router.message(Command("last"))
async def cmd_last(message: Message, user: User, session: AsyncSession) -> None:
    result = await recent_view(user, session)
    if result is None:
        await message.answer(_("Please send /start first to set things up."))
        return
    text, markup = result
    await message.answer(text, reply_markup=markup)


@router.callback_query(TxCallback.filter(F.action == TxAction.LIST))
async def on_list(callback: CallbackQuery, user: User, session: AsyncSession) -> None:
    result = await recent_view(user, session)
    if result is not None:
        await edit_callback_message(callback, *result)
    await callback.answer()


@router.callback_query(TxCallback.filter(F.action.in_({TxAction.OPEN, TxAction.BACK})))
async def on_open(
    callback: CallbackQuery,
    callback_data: TxCallback,
    user: User,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    await state.clear()
    try:
        view = await TransactionService(session).get(user, callback_data.tx_id)
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    await edit_callback_message(
        callback, transaction_card(view, *card_context(user)), tx_markup(view, user)
    )
    await callback.answer()


@router.callback_query(TxCallback.filter(F.action == TxAction.DELETE))
async def on_delete(
    callback: CallbackQuery, callback_data: TxCallback, user: User, session: AsyncSession
) -> None:
    try:
        view = await TransactionService(session).get(user, callback_data.tx_id)
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    await edit_callback_message(
        callback,
        transaction_card(view, *card_context(user)) + "\n\n" + _("🗑 Delete this record?"),
        delete_confirm_keyboard(view.id),
    )
    await callback.answer()


@router.callback_query(TxCallback.filter(F.action == TxAction.DELETE_CONFIRM))
async def on_delete_confirm(
    callback: CallbackQuery, callback_data: TxCallback, user: User, session: AsyncSession
) -> None:
    try:
        await TransactionService(session).delete(user, callback_data.tx_id)
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    result = await recent_view(user, session)
    if result is not None:
        await edit_callback_message(callback, *result)
    await callback.answer(_("🗑 Deleted"))


@router.callback_query(TxCallback.filter(F.action == TxAction.CATEGORY))
async def on_tx_category(
    callback: CallbackQuery, callback_data: TxCallback, user: User, session: AsyncSession
) -> None:
    service = TransactionService(session)
    try:
        view = await service.get(user, callback_data.tx_id)
        categories = await service.categories_for(user, view.id)
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    await edit_callback_message(
        callback,
        transaction_card(view, *card_context(user)) + "\n\n" + _("🏷 Choose a category:"),
        tx_category_picker(view.id, categories, user.language, view.transaction.category_id),
    )
    await callback.answer()


@router.callback_query(TxCategoryCallback.filter())
async def on_tx_category_pick(
    callback: CallbackQuery, callback_data: TxCategoryCallback, user: User, session: AsyncSession
) -> None:
    try:
        view = await TransactionService(session).set_category(
            user, callback_data.tx_id, callback_data.category_id
        )
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    await edit_callback_message(
        callback, transaction_card(view, *card_context(user)), tx_markup(view, user)
    )
    await callback.answer()


_TX_FIELDS = {
    TxAction.AMOUNT: EditField.AMOUNT,
    TxAction.NOTE: EditField.NOTE,
    TxAction.DATE: EditField.DATE,
}


@router.callback_query(
    TxCallback.filter(F.action.in_({TxAction.AMOUNT, TxAction.NOTE, TxAction.DATE}))
)
async def on_tx_field(
    callback: CallbackQuery,
    callback_data: TxCallback,
    user: User,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    try:
        await TransactionService(session).categories_for(user, callback_data.tx_id)  # access check
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    await start_edit(
        callback,
        state,
        target=EditTarget.TRANSACTION,
        target_id=callback_data.tx_id,
        field=_TX_FIELDS[callback_data.action],
    )
