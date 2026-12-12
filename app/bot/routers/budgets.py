"""/budget (/byudjet): monthly limits of the active space and its categories."""

from __future__ import annotations

from html import escape

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.i18n import gettext as _
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import BudgetAction, BudgetCallback
from app.bot.cards import budget_label, category_label
from app.bot.commands import BUDGET_COMMANDS
from app.bot.formatting import currency_label
from app.bot.keyboards.drafts import BTN_BACK
from app.bot.planning_cards import budget_prompt, budgets_text
from app.bot.routers.common import edit_callback_message
from app.bot.routers.drafts import EXPECTED, explain_error
from app.bot.states import BudgetStates
from app.models import User
from app.services import BudgetOverview, BudgetService
from app.services.errors import InvalidInputError, NotFoundError

router = Router(name="budgets")

# Category budgets listed on the removal screen (there are far fewer categories in practice).
MAX_BUTTONS = 50


def _cb(action: BudgetAction, space_id: int, ref: int = 0) -> BudgetCallback:
    return BudgetCallback(action=action, space_id=space_id, ref=ref)


def budgets_view(overview: BudgetOverview, user: User) -> tuple[str, InlineKeyboardMarkup | None]:
    text = budgets_text(overview, user.language)
    if not overview.can_manage:
        return text, None
    sid = overview.space.id
    b = InlineKeyboardBuilder()
    b.button(
        text=_("✏️ Change the space budget") if overview.total else _("🎯 Set the space budget"),
        callback_data=_cb(BudgetAction.SET, sid),
    )
    b.button(text=_("🏷 Category budget"), callback_data=_cb(BudgetAction.CATEGORIES, sid))
    if overview.items:
        b.button(text=_("🗑 Remove a budget"), callback_data=_cb(BudgetAction.REMOVE_PICK, sid))
    b.adjust(1)
    return text, b.as_markup()


def _back(b: InlineKeyboardBuilder, space_id: int) -> None:
    b.button(text=_(BTN_BACK), callback_data=_cb(BudgetAction.LIST, space_id))


@router.message(Command(*BUDGET_COMMANDS))
async def cmd_budget(
    message: Message, user: User, session: AsyncSession, state: FSMContext
) -> None:
    await state.clear()
    try:
        overview = await BudgetService(session).overview(user)
    except NotFoundError:
        await message.answer(_("Please send /start first to set things up."))
        return
    text, markup = budgets_view(overview, user)
    await message.answer(text, reply_markup=markup)


@router.callback_query(BudgetCallback.filter(F.action == BudgetAction.LIST))
async def on_list(
    callback: CallbackQuery,
    callback_data: BudgetCallback,
    user: User,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    await state.clear()
    try:
        overview = await BudgetService(session).overview(user, callback_data.space_id)
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    await edit_callback_message(callback, *budgets_view(overview, user))
    await callback.answer()


@router.callback_query(BudgetCallback.filter(F.action == BudgetAction.CATEGORIES))
async def on_categories(
    callback: CallbackQuery, callback_data: BudgetCallback, user: User, session: AsyncSession
) -> None:
    service = BudgetService(session)
    try:
        categories = await service.expense_categories(user, callback_data.space_id)
        overview = await service.overview(user, callback_data.space_id)
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    budgeted = {item.category.id for item in overview.by_category if item.category}
    b = InlineKeyboardBuilder()
    for category in categories:
        mark = "✅ " if category.id in budgeted else ""
        b.button(
            text=f"{mark}{category.emoji} {category.name(user.language)}",
            callback_data=_cb(BudgetAction.SET, overview.space.id, category.id),
        )
    _back(b, overview.space.id)
    b.adjust(*[2] * (len(categories) // 2), *([1] if len(categories) % 2 else []), 1)
    await edit_callback_message(callback, _("🏷 Choose a category for the budget:"), b.as_markup())
    await callback.answer()


@router.callback_query(BudgetCallback.filter(F.action == BudgetAction.SET))
async def on_set(
    callback: CallbackQuery,
    callback_data: BudgetCallback,
    user: User,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    service = BudgetService(session)
    try:
        categories = await service.expense_categories(user, callback_data.space_id)
        space = (await service.overview(user, callback_data.space_id)).space
        category = next((c for c in categories if c.id == callback_data.ref), None)
        if callback_data.ref and category is None:
            raise NotFoundError("category")
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    await state.set_state(BudgetStates.amount)
    await state.set_data({"space_id": space.id, "category_id": category.id if category else None})
    label = category_label(category, user.language) if category else escape(space.name)
    if isinstance(callback.message, Message):
        await callback.message.answer(budget_prompt(label, currency_label(space.base_currency)))
    await callback.answer()


@router.message(StateFilter(BudgetStates.amount), F.text, ~F.text.startswith("/"))
async def on_amount(message: Message, user: User, session: AsyncSession, state: FSMContext) -> None:
    data = await state.get_data()
    service = BudgetService(session)
    space_id = int(data["space_id"])
    try:
        await service.set_limit(user, space_id, data["category_id"], message.text or "")
        overview = await service.overview(user, space_id)
    except InvalidInputError:
        currency = (await service.overview(user, space_id)).space.base_currency
        await message.answer(
            _(
                "🤔 I didn't understand that. Send one amount in {currency}, "
                "e.g. <i>2 mln</i> or <i>500k</i>."
            ).format(currency=currency_label(currency))
            + "\n"
            + _("/cancel — stop editing")
        )
        return
    except EXPECTED:
        await state.clear()
        await message.answer(_("This budget can't be changed anymore."))
        return
    await state.clear()
    text, markup = budgets_view(overview, user)
    await message.answer(_("✅ Budget saved.") + "\n\n" + text, reply_markup=markup)


@router.callback_query(BudgetCallback.filter(F.action == BudgetAction.REMOVE_PICK))
async def on_remove_pick(
    callback: CallbackQuery, callback_data: BudgetCallback, user: User, session: AsyncSession
) -> None:
    try:
        overview = await BudgetService(session).overview(user, callback_data.space_id)
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    b = InlineKeyboardBuilder()
    for item in overview.items[:MAX_BUTTONS]:
        # Button labels are plain text: no HTML escaping here.
        label = (
            f"{item.category.emoji} {item.category.name(user.language)}"
            if item.category
            else budget_label(item, user.language)
        )
        b.button(
            text=f"🗑 {label}",
            callback_data=_cb(BudgetAction.REMOVE, overview.space.id, item.budget.id),
        )
    _back(b, overview.space.id)
    b.adjust(1)
    await edit_callback_message(callback, _("🗑 Which budget should I remove?"), b.as_markup())
    await callback.answer()


@router.callback_query(BudgetCallback.filter(F.action == BudgetAction.REMOVE))
async def on_remove(
    callback: CallbackQuery, callback_data: BudgetCallback, user: User, session: AsyncSession
) -> None:
    service = BudgetService(session)
    try:
        budget = await service.remove(user, callback_data.ref)
        overview = await service.overview(user, budget.space_id)
    except EXPECTED as exc:
        await explain_error(callback, exc)
        return
    await edit_callback_message(callback, *budgets_view(overview, user))
    await callback.answer(_("🗑 Budget removed"))
