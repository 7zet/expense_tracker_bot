"""CallbackData factories (keep each packed payload well under Telegram's 64-byte limit)."""

from __future__ import annotations

from enum import StrEnum

from aiogram.filters.callback_data import CallbackData

from app.domain.enums import Language, RecurringFrequency
from app.domain.export import ExportPeriod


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
    SETTINGS = "set"  # the space settings screen
    NEW = "new"  # start the /newspace wizard
    ARCHIVED = "arch"  # list of archived spaces
    RENAME = "ren"
    DESCRIPTION = "desc"
    MEMBERS = "mem"
    INVITES = "inv"
    MUTE = "mute"
    UNMUTE = "unmute"
    MUTE_HERE = "mutehere"  # from a notification: mute, answer with an alert only
    LEAVE = "leave"
    LEAVE_CONFIRM = "leaveok"
    TRANSFER = "xfer"  # pick the new owner
    ARCHIVE = "archive"
    ARCHIVE_CONFIRM = "archiveok"
    DELETE = "del"
    DELETE_CONFIRM = "delok"


class SpaceCallback(CallbackData, prefix="sp"):
    action: SpaceAction
    space_id: int


class SpaceCurrencyCallback(CallbackData, prefix="spc"):
    space_id: int
    currency: str


class MemberAction(StrEnum):
    OPEN = "open"
    ROLE = "role"  # set `role`
    REMOVE = "rm"
    REMOVE_CONFIRM = "rmok"
    TRANSFER = "xfer"
    TRANSFER_CONFIRM = "xferok"


class MemberCallback(CallbackData, prefix="mb"):
    action: MemberAction
    space_id: int
    user_id: int
    role: str = ""


class InviteAction(StrEnum):
    NEW = "new"  # wizard: role → days → uses → create
    REVOKE = "rev"


class InviteCallback(CallbackData, prefix="iv"):
    action: InviteAction
    space_id: int
    invite_id: int = 0
    role: str = ""
    days: int = 0
    uses: int = 0


class NewSpaceStep(StrEnum):
    TYPE = "type"
    CURRENCY = "cur"
    SKIP_DESCRIPTION = "skip"
    CANCEL = "cancel"


class NewSpaceCallback(CallbackData, prefix="ns"):
    step: NewSpaceStep
    value: str = ""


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
    RECURRING = "rec"  # "make recurring": opens the schedule picker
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


class BatchAction(StrEnum):
    SAVE_ALL = "save"
    REVIEW = "review"


class ForwardBatchCallback(CallbackData, prefix="fb"):
    """Summary card of a burst of forwarded notifications (`batch_id`: 12 URL-safe chars)."""

    action: BatchAction
    batch_id: str


class BudgetAction(StrEnum):
    LIST = "list"
    SET = "set"  # type a limit; `ref` = category id, 0 = the whole space
    CATEGORIES = "cats"
    REMOVE_PICK = "rmpick"
    REMOVE = "rm"  # `ref` = budget id


class BudgetCallback(CallbackData, prefix="bg"):
    action: BudgetAction
    space_id: int
    ref: int = 0


class RecurringScheduleCallback(CallbackData, prefix="rs"):
    """Wizard started from a record: frequency → day. Empty frequency = back to the first step,
    `day=-1` = not chosen yet."""

    tx_id: int
    frequency: RecurringFrequency | None = None
    day: int = -1


class RecurringAction(StrEnum):
    LIST = "list"
    OPEN = "open"
    PAUSE = "pause"
    RESUME = "resume"
    DELETE = "del"
    DELETE_CONFIRM = "delok"
    CLOSE = "close"  # leave the schedule picker


class RecurringCallback(CallbackData, prefix="rc"):
    action: RecurringAction
    rule_id: int = 0


class ExportCallback(CallbackData, prefix="ex"):
    """`period` empty: the space was just picked; `space_id` 0: back to the space list."""

    space_id: int
    period: ExportPeriod | None = None


class DeleteMeStep(StrEnum):
    ASK = "ask"
    CONFIRM = "ok"
    CANCEL = "no"


class DeleteMeCallback(CallbackData, prefix="dm"):
    step: DeleteMeStep
