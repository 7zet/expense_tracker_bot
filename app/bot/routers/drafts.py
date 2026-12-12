"""Confirmation card callbacks: save, space, category, edit (FSM), cancel, undo."""

from __future__ import annotations

from dataclasses import replace
from functools import partial

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.utils.i18n import I18n
from aiogram.utils.i18n import gettext as _
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import (
    DraftAction,
    DraftCallback,
    DraftPickCallback,
    PickKind,
    SpaceAction,
    SpaceCallback,
    TxAction,
    TxCallback,
)
from app.bot.cards import (
    cancelled_card,
    draft_card,
    expired_text,
    record_notification,
    saved_card,
    transaction_card,
)
from app.bot.keyboards.drafts import (
    category_picker,
    draft_edit_keyboard,
    draft_keyboard,
    saved_keyboard,
    space_picker,
    transaction_keyboard,
)
from app.bot.notify import AfterCommit, defer, send_localized
from app.bot.planning_cards import budget_warning_text
from app.bot.routers.common import card_context, edit_callback_message, fx_service
from app.bot.states import EditField, EditStates, EditTarget
from app.domain.enums import Source
from app.domain.permissions import Action, can_modify_record, is_allowed
from app.logging import get_logger
from app.models import User
from app.services import (
    BudgetService,
    BudgetWarning,
    DraftService,
    DraftView,
    SpaceService,
    TransactionService,
    TransactionView,
)
from app.services.errors import (
    DraftClosedError,
    DraftExpiredError,
    InvalidInputError,
    PermissionDeniedError,
    ServiceError,
    SpaceArchivedError,
    UndoExpiredError,
)
from app.services.fx import FxContext

log = get_logger(__name__)

router = Router(name="drafts")


def render_draft(view: DraftView, user: User) -> str:
    return draft_card(view, *card_context(user))


def tx_markup(view: TransactionView, user: User) -> InlineKeyboardMarkup:
    is_own = view.transaction.created_by == user.id
    return transaction_keyboard(
        view.id,
        can_edit=can_modify_record(view.role, is_own=is_own),
        can_delete=can_modify_record(view.role, is_own=is_own, delete=True),
        can_repeat=view.transaction.source is not Source.RECURRING
        and not view.space.is_archived
        and is_allowed(view.role, Action.ADD_RECORD, view.space.type),
    )


async def explain_error(callback: CallbackQuery, exc: ServiceError | PermissionDeniedError) -> None:
    """Translate a service error into an alert (and close expired cards)."""
    if isinstance(exc, DraftExpiredError):
        await edit_callback_message(callback, expired_text())
        await callback.answer(expired_text(), show_alert=True)
    elif isinstance(exc, DraftClosedError):
        await callback.answer(_("This draft has already been handled."), show_alert=True)
    elif isinstance(exc, PermissionDeniedError):
        await callback.answer(_("🔒 You don't have permission to do that."), show_alert=True)
    elif isinstance(exc, SpaceArchivedError):
        await callback.answer(_("This space is archived."), show_alert=True)
    elif isinstance(exc, UndoExpiredError):
        await callback.answer(
            _("It's too late to undo. Use /last to delete the record."), show_alert=True
        )
    else:
        await callback.answer(_("Not found. It may have been deleted."), show_alert=True)


EXPECTED = (ServiceError, PermissionDeniedError)


# ------------------------------------------------------------------------------ draft card
def mute_markup(space_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=_("🔕 Mute this space"),
                    callback_data=SpaceCallback(
                        action=SpaceAction.MUTE_HERE, space_id=space_id
                    ).pack(),
                )
            ]
        ]
    )


async def notify_members(
    session: AsyncSession,
    saved: TransactionView,
    user: User,
    bot: Bot | None,
    i18n: I18n | None,
    after_commit: AfterCommit | None,
) -> None:
    """Tell the other (non-muted) members of a team/trip space about the new record."""
    if bot is None or i18n is None:
        return
    recipients = await SpaceService(session).record_recipients(saved.space, user.id)
    if not recipients:
        return

    def render(recipient: User) -> tuple[str, InlineKeyboardMarkup | None]:
        return record_notification(saved, recipient.language), mute_markup(saved.space.id)

    await defer(after_commit, lambda: send_localized(bot, i18n, recipients, render))


async def warn_budgets(
    session: AsyncSession,
    saved: list[TransactionView],
    user: User,
    bot: Bot | None,
    i18n: I18n | None,
    after_commit: AfterCommit | None,
) -> None:
    """80 % / 100 % budget warnings caused by the records just saved. Best effort: a failure
    here never undoes the save."""
    if bot is None or i18n is None:
        return
    # One check per space + category is enough; a stable order keeps row locks deadlock-free.
    checks = {(v.space.id, v.transaction.category_id or 0): v for v in saved}
    warnings: list[BudgetWarning] = []
    service = BudgetService(session)
    for _key, view in sorted(checks.items(), key=lambda item: item[0]):
        try:
            async with session.begin_nested():
                warnings += await service.check_after_save(view, user)
        except SQLAlchemyError as exc:
            log.warning("budget.check_failed", error=type(exc).__name__)
    for warning in warnings:

        def render(
            recipient: User, warning: BudgetWarning = warning
        ) -> tuple[str, InlineKeyboardMarkup | None]:
            return budget_warning_text(warning, recipient.language), None

        await defer(
            after_commit,
            partial(send_localized, bot, i18n, warning.recipients, render),
        )


@router.callback_query(DraftCallback.filter(F.action == DraftAction.SAVE))
async def on_save(
    callback: CallbackQuery,
    callback_data: DraftCallback,
    user: User,
    session: AsyncSession,
    fx: FxContext | None = None,
    bot: Bot | None = None,
    i18n: I18n | None = None,
    after_commit: AfterCommit | None = None,
) -> None:
    service = TransactionService(session, fx=fx_service(session, fx))
    try:
        saved = await service.create_from_draft(user, callback_data.draft_id)
        # The saved card shows the stored FX snapshot, not a fresh preview.
        view = replace(
            await service.drafts.get_view(user, callback_data.draft_id),
            conversion=saved.conversion,
        )
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    await edit_callback_message(
        callback,
        saved_card(view, *card_context(user)),
        saved_keyboard(saved.id, can_repeat=saved.transaction.source is not Source.RECURRING),
    )
    await callback.answer(_("✅ Saved"))
    await notify_members(session, saved, user, bot, i18n, after_commit)
    await warn_budgets(session, [saved], user, bot, i18n, after_commit)


@router.callback_query(DraftCallback.filter(F.action == DraftAction.CANCEL))
async def on_cancel(
    callback: CallbackQuery,
    callback_data: DraftCallback,
    user: User,
    session: AsyncSession,
    fx: FxContext | None = None,
) -> None:
    try:
        view = await DraftService(session, fx=fx_service(session, fx)).cancel(
            user, callback_data.draft_id
        )
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    await edit_callback_message(callback, cancelled_card(view, *card_context(user)))
    await callback.answer()


@router.callback_query(DraftCallback.filter(F.action == DraftAction.BACK))
async def on_back(
    callback: CallbackQuery,
    callback_data: DraftCallback,
    user: User,
    session: AsyncSession,
    state: FSMContext,
    fx: FxContext | None = None,
) -> None:
    await state.clear()
    try:
        view = await DraftService(session, fx=fx_service(session, fx)).get_pending_view(
            user, callback_data.draft_id
        )
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    await edit_callback_message(callback, render_draft(view, user), draft_keyboard(view.id))
    await callback.answer()


@router.callback_query(DraftCallback.filter(F.action == DraftAction.SPACE))
async def on_space(
    callback: CallbackQuery,
    callback_data: DraftCallback,
    user: User,
    session: AsyncSession,
    fx: FxContext | None = None,
) -> None:
    service = DraftService(session, fx=fx_service(session, fx))
    try:
        view = await service.get_pending_view(user, callback_data.draft_id)
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    spaces = await service.writable_spaces(user)
    if len(spaces) <= 1:
        await callback.answer(
            _(
                "You have only one space you can add records to. "
                "Create a shared one with /newspace."
            ),
            show_alert=True,
        )
        return
    await edit_callback_message(
        callback,
        render_draft(view, user) + "\n\n" + _("📂 Choose a space:"),
        space_picker(view.id, spaces, view.space.id),
    )
    await callback.answer()


@router.callback_query(DraftCallback.filter(F.action == DraftAction.CATEGORY))
async def on_category(
    callback: CallbackQuery,
    callback_data: DraftCallback,
    user: User,
    session: AsyncSession,
    fx: FxContext | None = None,
) -> None:
    service = DraftService(session, fx=fx_service(session, fx))
    try:
        view = await service.get_pending_view(user, callback_data.draft_id)
        categories = await service.categories_for(user, view.id)
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    await edit_callback_message(
        callback,
        render_draft(view, user) + "\n\n" + _("🏷 Choose a category:"),
        category_picker(view.id, categories, user.language, view.payload.category_id),
    )
    await callback.answer()


@router.callback_query(DraftPickCallback.filter())
async def on_pick(
    callback: CallbackQuery,
    callback_data: DraftPickCallback,
    user: User,
    session: AsyncSession,
    fx: FxContext | None = None,
) -> None:
    service = DraftService(session, fx=fx_service(session, fx))
    try:
        if callback_data.kind is PickKind.SPACE:
            view = await service.set_space(user, callback_data.draft_id, callback_data.value)
        else:
            view = await service.set_category(user, callback_data.draft_id, callback_data.value)
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    await edit_callback_message(callback, render_draft(view, user), draft_keyboard(view.id))
    await callback.answer()


@router.callback_query(DraftCallback.filter(F.action == DraftAction.EDIT))
async def on_edit(
    callback: CallbackQuery,
    callback_data: DraftCallback,
    user: User,
    session: AsyncSession,
    fx: FxContext | None = None,
) -> None:
    try:
        view = await DraftService(session, fx=fx_service(session, fx)).get_pending_view(
            user, callback_data.draft_id
        )
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    await edit_callback_message(
        callback,
        render_draft(view, user) + "\n\n" + _("✏️ What do you want to change?"),
        draft_edit_keyboard(view.id),
    )
    await callback.answer()


# ------------------------------------------------------------------------------ edit FSM
def edit_prompt(field: EditField) -> str:
    if field is EditField.AMOUNT:
        return _("💵 Send the new amount, e.g. <i>45000</i>, <i>25k</i> or <i>3.5$</i>.")
    if field is EditField.NOTE:
        return _("📝 Send a note (or <b>-</b> to remove it).")
    return _("📅 Send the date: <i>bugun</i>, <i>kecha</i>, <i>05.12</i> or <i>05.12.2026</i>.")


async def start_edit(
    callback: CallbackQuery,
    state: FSMContext,
    *,
    target: EditTarget,
    target_id: int,
    field: EditField,
) -> None:
    message = callback.message
    await state.set_state(EditStates.value)
    await state.set_data(
        {
            "target": target.value,
            "id": target_id,
            "field": field.value,
            "chat_id": message.chat.id if isinstance(message, Message) else None,
            "message_id": message.message_id if isinstance(message, Message) else None,
        }
    )
    if isinstance(message, Message):
        await message.answer(edit_prompt(field) + "\n" + _("/cancel — stop editing"))
    await callback.answer()


_DRAFT_FIELDS = {
    DraftAction.AMOUNT: EditField.AMOUNT,
    DraftAction.NOTE: EditField.NOTE,
    DraftAction.DATE: EditField.DATE,
}


@router.callback_query(
    DraftCallback.filter(F.action.in_({DraftAction.AMOUNT, DraftAction.NOTE, DraftAction.DATE}))
)
async def on_draft_field(
    callback: CallbackQuery,
    callback_data: DraftCallback,
    user: User,
    session: AsyncSession,
    state: FSMContext,
    fx: FxContext | None = None,
) -> None:
    try:
        await DraftService(session, fx=fx_service(session, fx)).get_pending_view(
            user, callback_data.draft_id
        )
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    await start_edit(
        callback,
        state,
        target=EditTarget.DRAFT,
        target_id=callback_data.draft_id,
        field=_DRAFT_FIELDS[callback_data.action],
    )


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    had_state = await state.get_state() is not None
    await state.clear()
    await message.answer(_("OK, editing stopped.") if had_state else _("Nothing to cancel."))


async def _apply_edit(
    session: AsyncSession,
    user: User,
    target: EditTarget,
    target_id: int,
    field: EditField,
    text: str,
    fx: FxContext | None = None,
) -> tuple[str, InlineKeyboardMarkup]:
    """Apply the value; returns (card text, keyboard) for the edited card."""
    if target is EditTarget.DRAFT:
        drafts = DraftService(session, fx=fx_service(session, fx))
        setter = {
            EditField.AMOUNT: drafts.set_amount,
            EditField.NOTE: drafts.set_note,
            EditField.DATE: drafts.set_date,
        }[field]
        view = await setter(user, target_id, text)
        return render_draft(view, user), draft_keyboard(view.id)
    transactions = TransactionService(session, fx=fx_service(session, fx))
    tx_setter = {
        EditField.AMOUNT: transactions.set_amount,
        EditField.NOTE: transactions.set_note,
        EditField.DATE: transactions.set_date,
    }[field]
    tx_view = await tx_setter(user, target_id, text)
    return transaction_card(tx_view, *card_context(user)), tx_markup(tx_view, user)


@router.message(StateFilter(EditStates.value), F.text, ~F.text.startswith("/"))
async def on_edit_value(
    message: Message,
    user: User,
    session: AsyncSession,
    state: FSMContext,
    bot: Bot,
    fx: FxContext | None = None,
) -> None:
    data = await state.get_data()
    target = EditTarget(data["target"])
    field = EditField(data["field"])
    try:
        text, markup = await _apply_edit(
            session, user, target, int(data["id"]), field, message.text or "", fx
        )
    except InvalidInputError:
        await message.answer(_("🤔 I didn't understand that.") + "\n" + edit_prompt(field))
        return
    except EXPECTED:
        await state.clear()
        await message.answer(_("This record can no longer be edited."))
        return
    await state.clear()
    if data.get("chat_id") and data.get("message_id"):
        try:
            await bot.edit_message_text(
                text,
                chat_id=data["chat_id"],
                message_id=data["message_id"],
                reply_markup=markup,
            )
        except TelegramBadRequest:
            await message.answer(text, reply_markup=markup)
            return
    await message.answer(_("✅ Updated."))


# ------------------------------------------------------------------------------ undo
@router.callback_query(TxCallback.filter(F.action == TxAction.UNDO))
async def on_undo(
    callback: CallbackQuery,
    callback_data: TxCallback,
    user: User,
    session: AsyncSession,
    fx: FxContext | None = None,
) -> None:
    try:
        draft = await TransactionService(session, fx=fx_service(session, fx)).undo(
            user, callback_data.tx_id
        )
        view = (
            await DraftService(session, fx=fx_service(session, fx)).get_view(user, draft.id)
            if draft
            else None
        )
    except EXPECTED as exc:
        if isinstance(exc, UndoExpiredError) and isinstance(callback.message, Message):
            await callback.message.edit_reply_markup(reply_markup=None)
        await explain_error(callback, exc)
        return
    if view is None:
        await edit_callback_message(callback, _("↩️ Undone."))
    else:
        await edit_callback_message(callback, render_draft(view, user), draft_keyboard(view.id))
    await callback.answer(_("↩️ Undone"))
