"""CallbackData factories (keep each packed payload well under Telegram's 64-byte limit)."""

from __future__ import annotations

from enum import StrEnum

from aiogram.filters.callback_data import CallbackData

from app.domain.enums import Language


class LanguageOrigin(StrEnum):
    START = "start"
    SETTINGS = "settings"


class LanguageCallback(CallbackData, prefix="lang"):
    code: Language
    origin: LanguageOrigin


class SettingsAction(StrEnum):
    LANGUAGE = "language"


class SettingsCallback(CallbackData, prefix="set"):
    action: SettingsAction


class SpaceAction(StrEnum):
    ACTIVATE = "act"
    CURRENCY = "cur"  # open the base-currency picker
    LIST = "list"  # back to /spaces


class SpaceCallback(CallbackData, prefix="sp"):
    action: SpaceAction
    space_id: int


class SpaceCurrencyCallback(CallbackData, prefix="spc"):
    space_id: int
    currency: str


class DraftAction(StrEnum):
    SAVE = "save"
    SPACE = "space"
    CATEGORY = "cat"
    EDIT = "edit"
    CANCEL = "cancel"
    BACK = "back"
    AMOUNT = "amount"
    NOTE = "note"
    DATE = "date"


class DraftCallback(CallbackData, prefix="d"):
    action: DraftAction
    draft_id: int


class PickKind(StrEnum):
    SPACE = "s"
    CATEGORY = "c"


class DraftPickCallback(CallbackData, prefix="dp"):
    kind: PickKind
    draft_id: int
    value: int


class TxAction(StrEnum):
    UNDO = "undo"
    OPEN = "open"
    CATEGORY = "cat"
    AMOUNT = "amount"
    NOTE = "note"
    DATE = "date"
    DELETE = "del"
    DELETE_CONFIRM = "delok"
    BACK = "back"  # back to the transaction card
    LIST = "list"  # back to /last


class TxCallback(CallbackData, prefix="t"):
    action: TxAction
    tx_id: int


class TxCategoryCallback(CallbackData, prefix="tc"):
    tx_id: int
    category_id: int
