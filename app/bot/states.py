"""FSM states."""

from __future__ import annotations

from enum import StrEnum

from aiogram.fsm.state import State, StatesGroup


class EditTarget(StrEnum):
    DRAFT = "draft"
    TRANSACTION = "tx"


class EditField(StrEnum):
    AMOUNT = "amount"
    NOTE = "note"
    DATE = "date"


class EditStates(StatesGroup):
    """Waiting for a typed value; FSM data: target, id, field, chat_id, message_id."""

    value = State()


class NewSpaceStates(StatesGroup):
    """/newspace wizard; FSM data: type, name, currency, starts_on, ends_on (ISO dates)."""

    type = State()
    name = State()
    currency = State()
    start = State()
    end = State()
    description = State()


class SpaceEditField(StrEnum):
    NAME = "name"
    DESCRIPTION = "desc"


class SpaceEditStates(StatesGroup):
    """Waiting for a new name/description; FSM data: space_id, field, chat_id, message_id."""

    value = State()


class BudgetStates(StatesGroup):
    """Waiting for a monthly limit; FSM data: space_id, category_id (None = whole space)."""

    amount = State()
