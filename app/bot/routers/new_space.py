"""/newspace wizard (FSM): type → name → base currency → (trip: start, end) → description.

Personal spaces are not offered (every user has exactly one, created at /start).
"""

from __future__ import annotations

from datetime import date
from html import escape
from typing import Any, Final

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.utils.i18n import gettext as _
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import NewSpaceCallback, NewSpaceStep, SpaceAction, SpaceCallback
from app.bot.i18n import N_
from app.bot.routers.common import edit_callback_message
from app.bot.routers.space_settings import settings_view
from app.bot.routers.spaces import BASE_CURRENCIES
from app.bot.states import NewSpaceStates
from app.bot.texts import space_type_hint, space_type_label
from app.domain.enums import SpaceType
from app.domain.spaces import (
    InvalidSpaceNameError,
    normalize_description,
    normalize_space_name,
    parse_trip_date,
    trip_bounds,
)
from app.models import User
from app.services import SpaceService
from app.services.drafts import user_tz, utcnow

router = Router(name="new_space")

NEW_SPACE_TYPES: Final = (SpaceType.TEAM, SpaceType.TRIP, SpaceType.PROJECT)
TYPE_ICONS: Final = {SpaceType.TEAM: "👨‍👩‍👧", SpaceType.TRIP: "✈️", SpaceType.PROJECT: "💼"}
BTN_SKIP: Final = N_("⏭ Skip")
BTN_CANCEL_WIZARD: Final = N_("✖️ Cancel")


def _cancel_button() -> InlineKeyboardButton:
    return InlineKeyboardButton(
        text=_(BTN_CANCEL_WIZARD),
        callback_data=NewSpaceCallback(step=NewSpaceStep.CANCEL).pack(),
    )


def type_view() -> tuple[str, InlineKeyboardMarkup]:
    lines = [_("➕ <b>New space</b>"), "", _("What kind of space is it?")]
    b = InlineKeyboardBuilder()
    for space_type in NEW_SPACE_TYPES:
        icon = TYPE_ICONS[space_type]
        lines.append(
            f"{icon} <b>{space_type_label(space_type)}</b> — {space_type_hint(space_type)}"
        )
        b.row(
            InlineKeyboardButton(
                text=f"{icon} {space_type_label(space_type)}",
                callback_data=NewSpaceCallback(
                    step=NewSpaceStep.TYPE, value=space_type.value
                ).pack(),
            )
        )
    b.row(_cancel_button())
    return "\n".join(lines), b.as_markup()


def currency_view() -> tuple[str, InlineKeyboardMarkup]:
    b = InlineKeyboardBuilder()
    for currency in BASE_CURRENCIES:
        b.button(
            text=currency,
            callback_data=NewSpaceCallback(step=NewSpaceStep.CURRENCY, value=currency),
        )
    b.adjust(4)
    b.row(_cancel_button())
    text = _(
        "💱 Choose the base currency. Totals and reports of the space are kept in it; records "
        "in other currencies are converted at the CBU rate."
    )
    return text, b.as_markup()


def description_prompt() -> tuple[str, InlineKeyboardMarkup]:
    b = InlineKeyboardBuilder()
    b.button(text=_(BTN_SKIP), callback_data=NewSpaceCallback(step=NewSpaceStep.SKIP_DESCRIPTION))
    b.row(_cancel_button())
    text = _(
        "📝 Describe the space in a few words (optional), e.g. <i>Family budget: rent, "
        "groceries, utilities</i> or <i>Samarkand trip with friends</i>.\n"
        "I use it to suggest the right space for your records."
    )
    return text, b.as_markup()


async def start_wizard(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(NewSpaceStates.type)
    text, markup = type_view()
    await message.answer(text, reply_markup=markup)


@router.message(Command("newspace"))
async def cmd_newspace(message: Message, user: User, state: FSMContext) -> None:
    if user.active_space_id is None:
        await message.answer(_("Please send /start first to set things up."))
        return
    await start_wizard(message, state)


@router.callback_query(SpaceCallback.filter(F.action == SpaceAction.NEW))
async def on_new_from_list(callback: CallbackQuery, state: FSMContext) -> None:
    if isinstance(callback.message, Message):
        await start_wizard(callback.message, state)
    await callback.answer()


@router.callback_query(NewSpaceCallback.filter(F.step == NewSpaceStep.CANCEL))
async def on_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await edit_callback_message(callback, _("OK, no new space."))
    await callback.answer()


@router.callback_query(
    StateFilter(NewSpaceStates.type), NewSpaceCallback.filter(F.step == NewSpaceStep.TYPE)
)
async def on_type(
    callback: CallbackQuery, callback_data: NewSpaceCallback, state: FSMContext
) -> None:
    try:
        space_type = SpaceType(callback_data.value)
    except ValueError:
        space_type = SpaceType.PERSONAL
    if space_type not in NEW_SPACE_TYPES:
        await callback.answer()
        return
    await state.update_data(type=space_type.value)
    await state.set_state(NewSpaceStates.name)
    await edit_callback_message(
        callback,
        _("{icon} <b>{type}</b>\n\nSend a name for the space (up to 64 characters).").format(
            icon=TYPE_ICONS[space_type], type=space_type_label(space_type)
        )
        + "\n"
        + _("/cancel — stop"),
    )
    await callback.answer()


@router.message(StateFilter(NewSpaceStates.name), F.text, ~F.text.startswith("/"))
async def on_name(message: Message, state: FSMContext) -> None:
    try:
        name = normalize_space_name(message.text or "")
    except InvalidSpaceNameError:
        await message.answer(_("🤔 That name doesn't fit. Send 1–64 characters."))
        return
    await state.update_data(name=name)
    await state.set_state(NewSpaceStates.currency)
    text, markup = currency_view()
    await message.answer(text, reply_markup=markup)


@router.callback_query(
    StateFilter(NewSpaceStates.currency), NewSpaceCallback.filter(F.step == NewSpaceStep.CURRENCY)
)
async def on_currency(
    callback: CallbackQuery, callback_data: NewSpaceCallback, state: FSMContext
) -> None:
    if callback_data.value not in BASE_CURRENCIES:
        await callback.answer()
        return
    await state.update_data(currency=callback_data.value)
    data = await state.get_data()
    if data.get("type") == SpaceType.TRIP.value:
        await state.set_state(NewSpaceStates.start)
        await edit_callback_message(callback, trip_date_prompt(start=True))
    else:
        await state.set_state(NewSpaceStates.description)
        await edit_callback_message(callback, *description_prompt())
    await callback.answer()


def trip_date_prompt(*, start: bool) -> str:
    question = (
        _("📅 When does the trip start?") if start else _("📅 What is the last day of the trip?")
    )
    return (
        question
        + "\n"
        + _("For example: <i>bugun</i>, <i>ertaga</i>, <i>20.12</i> or <i>20.12.2026</i>.")
    )


def _today(user: User) -> date:
    return utcnow().astimezone(user_tz(user)).date()


@router.message(StateFilter(NewSpaceStates.start), F.text, ~F.text.startswith("/"))
async def on_start_date(message: Message, user: User, state: FSMContext) -> None:
    day = parse_trip_date(message.text or "", _today(user))
    if day is None:
        await message.answer(
            _("🤔 I didn't understand that date.") + "\n" + trip_date_prompt(start=True)
        )
        return
    await state.update_data(starts_on=day.isoformat())
    await state.set_state(NewSpaceStates.end)
    await message.answer(trip_date_prompt(start=False))


@router.message(StateFilter(NewSpaceStates.end), F.text, ~F.text.startswith("/"))
async def on_end_date(message: Message, user: User, state: FSMContext) -> None:
    data = await state.get_data()
    today = _today(user)
    day = parse_trip_date(message.text or "", today)
    starts_on = date.fromisoformat(data["starts_on"])
    if day is None:
        await message.answer(
            _("🤔 I didn't understand that date.") + "\n" + trip_date_prompt(start=False)
        )
        return
    if day < starts_on or day < today:
        await message.answer(
            _("📅 The last day can't be before the first day ({start}) or in the past.").format(
                start=f"{starts_on:%d.%m.%Y}"
            )
        )
        return
    try:
        trip_bounds(starts_on, day, user_tz(user))
    except ValueError:
        await message.answer(_("📅 A trip can last at most a year."))
        return
    await state.update_data(ends_on=day.isoformat())
    await state.set_state(NewSpaceStates.description)
    text, markup = description_prompt()
    await message.answer(text, reply_markup=markup)


async def _create(
    session: AsyncSession, user: User, state: FSMContext, description: str | None
) -> tuple[str, InlineKeyboardMarkup] | None:
    data: dict[str, Any] = await state.get_data()
    await state.clear()
    if not {"type", "name", "currency"} <= data.keys():
        return None
    space_type = SpaceType(data["type"])
    starts_at = ends_at = None
    if space_type is SpaceType.TRIP and data.get("starts_on") and data.get("ends_on"):
        starts_at, ends_at = trip_bounds(
            date.fromisoformat(data["starts_on"]),
            date.fromisoformat(data["ends_on"]),
            user_tz(user),
        )
    service = SpaceService(session)
    space = await service.create(
        user,
        name=data["name"],
        space_type=space_type,
        base_currency=data["currency"],
        description=normalize_description(description),
        starts_at=starts_at,
        ends_at=ends_at,
    )
    await service.set_active(user, space.id)
    text, markup = await settings_view(session, user, space.id)
    created = _(
        "✅ Space <b>{name}</b> is created and is now your active space.\n"
        "Invite people with 🔗 Invite links below."
    ).format(name=escape(space.name))
    return created + "\n\n" + text, markup


@router.message(StateFilter(NewSpaceStates.description), F.text, ~F.text.startswith("/"))
async def on_description(
    message: Message, user: User, session: AsyncSession, state: FSMContext
) -> None:
    result = await _create(session, user, state, message.text)
    if result is None:
        await message.answer(_("Something went wrong — please start again with /newspace."))
        return
    await message.answer(result[0], reply_markup=result[1])


@router.callback_query(
    StateFilter(NewSpaceStates.description),
    NewSpaceCallback.filter(F.step == NewSpaceStep.SKIP_DESCRIPTION),
)
async def on_skip_description(
    callback: CallbackQuery, user: User, session: AsyncSession, state: FSMContext
) -> None:
    result = await _create(session, user, state, None)
    if result is None:
        await edit_callback_message(
            callback, _("Something went wrong — please start again with /newspace.")
        )
    else:
        await edit_callback_message(callback, *result)
    await callback.answer()


@router.callback_query(NewSpaceCallback.filter())
async def on_stale_step(callback: CallbackQuery) -> None:
    """A button of an old wizard message (the FSM moved on or was cleared)."""
    await callback.answer(_("This step is over. Start again with /newspace."), show_alert=True)
