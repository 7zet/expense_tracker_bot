"""Recurring rules: "🔁 Make recurring" on a saved record, and /recurring (/takroriy)."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.i18n import gettext as _
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import (
    RecurringAction,
    RecurringCallback,
    RecurringScheduleCallback,
    TxAction,
    TxCallback,
)
from app.bot.cards import transaction_card
from app.bot.commands import RECURRING_COMMANDS
from app.bot.keyboards.drafts import BTN_BACK, BTN_CANCEL, BTN_DELETE, BTN_DELETE_CONFIRM
from app.bot.planning_cards import WEEKDAYS, rule_card, rule_created_text, rules_text
from app.bot.routers.common import card_context, edit_callback_message
from app.bot.routers.drafts import EXPECTED, explain_error
from app.domain.enums import RecurringFrequency
from app.domain.recurring import MONTH_DAYS
from app.models import User
from app.services import RecurringService, RuleView, TransactionService, TransactionView
from app.services.drafts import user_tz

router = Router(name="recurring")

# Telegram allows 100 buttons per message; the list text stays readable far below that.
MAX_LISTED = 50


# ------------------------------------------------------------------------------ create
def frequency_keyboard(tx_id: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(
        text=_("🗓 Every month"),
        callback_data=RecurringScheduleCallback(tx_id=tx_id, frequency=RecurringFrequency.MONTHLY),
    )
    b.button(
        text=_("📅 Every week"),
        callback_data=RecurringScheduleCallback(tx_id=tx_id, frequency=RecurringFrequency.WEEKLY),
    )
    b.button(text=_(BTN_CANCEL), callback_data=RecurringCallback(action=RecurringAction.CLOSE))
    b.adjust(2, 1)
    return b.as_markup()


def day_keyboard(
    view: TransactionView, frequency: RecurringFrequency, user: User
) -> InlineKeyboardMarkup:
    """Days of the month / week; the record's own day is marked."""
    local = view.transaction.occurred_at.astimezone(user_tz(user))
    b = InlineKeyboardBuilder()
    if frequency is RecurringFrequency.MONTHLY:
        choices = [(day, str(day)) for day in MONTH_DAYS]
        current, rows = local.day, [7, 7, 7, 7, 3]
    else:
        choices = [(day, _(name)) for day, name in enumerate(WEEKDAYS)]
        current, rows = local.weekday(), [2, 2, 2, 1]
    for day, label in choices:
        b.button(
            text=f"· {label} ·" if day == current else label,
            callback_data=RecurringScheduleCallback(tx_id=view.id, frequency=frequency, day=day),
        )
    b.button(text=_(BTN_BACK), callback_data=RecurringScheduleCallback(tx_id=view.id))
    b.adjust(*rows, 1)
    return b.as_markup()


@router.callback_query(TxCallback.filter(F.action == TxAction.RECURRING))
async def on_make_recurring(
    callback: CallbackQuery, callback_data: TxCallback, user: User, session: AsyncSession
) -> None:
    """A separate message: the saved card keeps its Undo button."""
    try:
        view = await TransactionService(session).get(user, callback_data.tx_id)
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    if isinstance(callback.message, Message):
        await callback.message.answer(
            transaction_card(view, *card_context(user)) + "\n\n" + _("🔁 How often?"),
            reply_markup=frequency_keyboard(view.id),
        )
    await callback.answer()


@router.callback_query(RecurringScheduleCallback.filter())
async def on_schedule(
    callback: CallbackQuery,
    callback_data: RecurringScheduleCallback,
    user: User,
    session: AsyncSession,
) -> None:
    frequency = callback_data.frequency
    try:
        if frequency is not None and callback_data.day >= 0:
            rule = await RecurringService(session).create_from_transaction(
                user, callback_data.tx_id, frequency, callback_data.day
            )
            await edit_callback_message(
                callback, rule_created_text(rule, user.language, user_tz(user))
            )
            await callback.answer()
            return
        view = await TransactionService(session).get(user, callback_data.tx_id)
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    card = transaction_card(view, *card_context(user)) + "\n\n"
    if frequency is None:
        await edit_callback_message(
            callback, card + _("🔁 How often?"), frequency_keyboard(view.id)
        )
    else:
        question = (
            _("🔁 On which day of the month?")
            if frequency is RecurringFrequency.MONTHLY
            else _("🔁 On which day of the week?")
        )
        await edit_callback_message(callback, card + question, day_keyboard(view, frequency, user))
    await callback.answer()


@router.callback_query(RecurringCallback.filter(F.action == RecurringAction.CLOSE))
async def on_close(callback: CallbackQuery) -> None:
    await edit_callback_message(callback, _("OK, the record stays a one-time one."))
    await callback.answer()


# ------------------------------------------------------------------------------ manage
def _button(b: InlineKeyboardBuilder, text: str, action: RecurringAction, rule_id: int = 0) -> None:
    b.button(text=text, callback_data=RecurringCallback(action=action, rule_id=rule_id))


async def rules_view(user: User, session: AsyncSession) -> tuple[str, InlineKeyboardMarkup]:
    views = (await RecurringService(session).list_for_user(user))[:MAX_LISTED]
    b = InlineKeyboardBuilder()
    for number, view in enumerate(views, start=1):
        _button(b, str(number), RecurringAction.OPEN, view.id)
    b.adjust(5)
    return rules_text(views, user.language), b.as_markup()


def rule_view(view: RuleView, user: User) -> tuple[str, InlineKeyboardMarkup]:
    b = InlineKeyboardBuilder()
    if view.rule.active:
        _button(b, _("⏸ Pause"), RecurringAction.PAUSE, view.id)
    else:
        _button(b, _("▶️ Resume"), RecurringAction.RESUME, view.id)
    _button(b, _(BTN_DELETE), RecurringAction.DELETE, view.id)
    _button(b, _(BTN_BACK), RecurringAction.LIST)
    b.adjust(2, 1)
    return rule_card(view, user.language, user_tz(user)), b.as_markup()


@router.message(Command(*RECURRING_COMMANDS))
async def cmd_recurring(message: Message, user: User, session: AsyncSession) -> None:
    if user.active_space_id is None:
        await message.answer(_("Please send /start first to set things up."))
        return
    text, markup = await rules_view(user, session)
    await message.answer(text, reply_markup=markup)


@router.callback_query(RecurringCallback.filter(F.action == RecurringAction.LIST))
async def on_list(callback: CallbackQuery, user: User, session: AsyncSession) -> None:
    await edit_callback_message(callback, *await rules_view(user, session))
    await callback.answer()


@router.callback_query(
    RecurringCallback.filter(
        F.action.in_({RecurringAction.OPEN, RecurringAction.PAUSE, RecurringAction.RESUME})
    )
)
async def on_rule(
    callback: CallbackQuery, callback_data: RecurringCallback, user: User, session: AsyncSession
) -> None:
    service = RecurringService(session)
    action = {
        RecurringAction.OPEN: service.get,
        RecurringAction.PAUSE: service.pause,
        RecurringAction.RESUME: service.resume,
    }[callback_data.action]
    try:
        view = await action(user, callback_data.rule_id)
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    await edit_callback_message(callback, *rule_view(view, user))
    await callback.answer()


@router.callback_query(RecurringCallback.filter(F.action == RecurringAction.DELETE))
async def on_delete(
    callback: CallbackQuery, callback_data: RecurringCallback, user: User, session: AsyncSession
) -> None:
    try:
        view = await RecurringService(session).get(user, callback_data.rule_id)
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    b = InlineKeyboardBuilder()
    _button(b, _(BTN_DELETE_CONFIRM), RecurringAction.DELETE_CONFIRM, view.id)
    _button(b, _(BTN_BACK), RecurringAction.OPEN, view.id)
    b.adjust(1)
    await edit_callback_message(
        callback,
        rule_card(view, user.language, user_tz(user))
        + "\n\n"
        + _("🗑 Delete this rule? Records already saved stay."),
        b.as_markup(),
    )
    await callback.answer()


@router.callback_query(RecurringCallback.filter(F.action == RecurringAction.DELETE_CONFIRM))
async def on_delete_confirm(
    callback: CallbackQuery, callback_data: RecurringCallback, user: User, session: AsyncSession
) -> None:
    try:
        await RecurringService(session).delete(user, callback_data.rule_id)
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    await edit_callback_message(callback, *await rules_view(user, session))
    await callback.answer(_("🗑 Deleted"))
