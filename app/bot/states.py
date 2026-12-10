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
