"""Inline keyboards for confirmation cards and saved records."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Final

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.i18n import gettext as _
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.bot.callbacks import (
    BatchAction,
    DraftAction,
    DraftCallback,
    DraftPickCallback,
    ForwardBatchCallback,
    PickKind,
    TxAction,
    TxCallback,
    TxCategoryCallback,
)
from app.bot.i18n import N_
from app.domain.enums import Language
from app.models import Category
from app.services import SpaceView, TransactionView

BTN_SAVE: Final = N_("✅ Save")
BTN_SPACE: Final = N_("📂 Space")
BTN_CATEGORY: Final = N_("🏷 Category")
BTN_EDIT: Final = N_("✏️ Edit")
BTN_CANCEL: Final = N_("❌ Cancel")
BTN_AMOUNT: Final = N_("💵 Amount")
BTN_NOTE: Final = N_("📝 Note")
BTN_DATE: Final = N_("📅 Date")
BTN_BACK: Final = N_("⬅️ Back")
BTN_UNDO: Final = N_("↩️ Undo")
BTN_DELETE: Final = N_("🗑 Delete")
BTN_RECURRING: Final = N_("🔁 Make recurring")
BTN_DELETE_CONFIRM: Final = N_("🗑 Yes, delete")


def draft_keyboard(draft_id: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(
        text=_(BTN_SAVE), callback_data=DraftCallback(action=DraftAction.SAVE, draft_id=draft_id)
    )
    b.button(
        text=_(BTN_SPACE), callback_data=DraftCallback(action=DraftAction.SPACE, draft_id=draft_id)
    )
    b.button(
        text=_(BTN_CATEGORY),
        callback_data=DraftCallback(action=DraftAction.CATEGORY, draft_id=draft_id),
    )
    b.button(
        text=_(BTN_EDIT), callback_data=DraftCallback(action=DraftAction.EDIT, draft_id=draft_id)
    )
    b.button(
        text=_(BTN_CANCEL),
        callback_data=DraftCallback(action=DraftAction.CANCEL, draft_id=draft_id),
    )
    b.adjust(1, 3, 1)
    return b.as_markup()


def draft_edit_keyboard(draft_id: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for label, action in (
        (BTN_AMOUNT, DraftAction.AMOUNT),
        (BTN_NOTE, DraftAction.NOTE),
        (BTN_DATE, DraftAction.DATE),
        (BTN_BACK, DraftAction.BACK),
    ):
        b.button(text=_(label), callback_data=DraftCallback(action=action, draft_id=draft_id))
    b.adjust(3, 1)
    return b.as_markup()


def space_picker(
    draft_id: int, spaces: Iterable[SpaceView], current_id: int
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for view in spaces:
        mark = "✅ " if view.space.id == current_id else ""
        b.button(
            text=f"{mark}{view.space.name}",
            callback_data=DraftPickCallback(
                kind=PickKind.SPACE, draft_id=draft_id, value=view.space.id
            ),
        )
    b.button(
        text=_(BTN_BACK), callback_data=DraftCallback(action=DraftAction.BACK, draft_id=draft_id)
    )
    b.adjust(1)
    return b.as_markup()


def category_picker(
    draft_id: int, categories: Iterable[Category], language: Language, current_id: int | None
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for category in categories:
        mark = "✅ " if category.id == current_id else ""
        b.button(
            text=f"{mark}{category.emoji} {category.name(language)}",
            callback_data=DraftPickCallback(
                kind=PickKind.CATEGORY, draft_id=draft_id, value=category.id
            ),
        )
    b.adjust(2)
    b.row(
        InlineKeyboardButton(
            text=_(BTN_BACK),
            callback_data=DraftCallback(action=DraftAction.BACK, draft_id=draft_id).pack(),
        )
    )
    return b.as_markup()


def saved_keyboard(tx_id: int, *, can_repeat: bool = True) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text=_(BTN_UNDO), callback_data=TxCallback(action=TxAction.UNDO, tx_id=tx_id))
    if can_repeat:
        b.button(
            text=_(BTN_RECURRING), callback_data=TxCallback(action=TxAction.RECURRING, tx_id=tx_id)
        )
    b.adjust(1)
    return b.as_markup()


# --------------------------------------------------------------------------- /last
def recent_keyboard(views: list[TransactionView]) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for number, view in enumerate(views, start=1):
        b.button(text=str(number), callback_data=TxCallback(action=TxAction.OPEN, tx_id=view.id))
    b.adjust(5)
    return b.as_markup()


def transaction_keyboard(
    tx_id: int, *, can_edit: bool, can_delete: bool, can_repeat: bool = False
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    sizes = []
    if can_edit:
        for label, action in (
            (BTN_AMOUNT, TxAction.AMOUNT),
            (BTN_NOTE, TxAction.NOTE),
            (BTN_DATE, TxAction.DATE),
            (BTN_CATEGORY, TxAction.CATEGORY),
        ):
            b.button(text=_(label), callback_data=TxCallback(action=action, tx_id=tx_id))
        sizes += [3, 1]
    if can_repeat:
        b.button(
            text=_(BTN_RECURRING), callback_data=TxCallback(action=TxAction.RECURRING, tx_id=tx_id)
        )
        sizes.append(1)
    if can_delete:
        b.button(text=_(BTN_DELETE), callback_data=TxCallback(action=TxAction.DELETE, tx_id=tx_id))
        sizes.append(1)
    b.button(text=_(BTN_BACK), callback_data=TxCallback(action=TxAction.LIST, tx_id=tx_id))
    sizes.append(1)
    b.adjust(*sizes)
    return b.as_markup()


def delete_confirm_keyboard(tx_id: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(
        text=_(BTN_DELETE_CONFIRM),
        callback_data=TxCallback(action=TxAction.DELETE_CONFIRM, tx_id=tx_id),
    )
    b.button(text=_(BTN_BACK), callback_data=TxCallback(action=TxAction.BACK, tx_id=tx_id))
    b.adjust(1)
    return b.as_markup()


def tx_category_picker(
    tx_id: int, categories: Iterable[Category], language: Language, current_id: int | None
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for category in categories:
        mark = "✅ " if category.id == current_id else ""
        b.button(
            text=f"{mark}{category.emoji} {category.name(language)}",
            callback_data=TxCategoryCallback(tx_id=tx_id, category_id=category.id),
        )
    b.adjust(2)
    b.row(
        InlineKeyboardButton(
            text=_(BTN_BACK), callback_data=TxCallback(action=TxAction.BACK, tx_id=tx_id).pack()
        )
    )
    return b.as_markup()


BTN_SAVE_ALL: Final = N_("✅ Save all")
BTN_REVIEW: Final = N_("👀 Review one by one")


def batch_keyboard(batch_id: str) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(
        text=_(BTN_SAVE_ALL),
        callback_data=ForwardBatchCallback(action=BatchAction.SAVE_ALL, batch_id=batch_id),
    )
    b.button(
        text=_(BTN_REVIEW),
        callback_data=ForwardBatchCallback(action=BatchAction.REVIEW, batch_id=batch_id),
    )
    b.adjust(1, 1)
    return b.as_markup()
