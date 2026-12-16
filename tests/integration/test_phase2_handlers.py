"""Text → card → save / undo / edit / cancel, /last and reports — handlers against the real DB."""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import Bot
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.i18n import I18n
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.fake import FakeProvider
from app.ai.parser import AIParser
from app.ai.schemas import LLMTransaction
from app.bot.callbacks import (
    DraftAction,
    DraftCallback,
    DraftPickCallback,
    PickKind,
    TxAction,
    TxCallback,
    TxCategoryCallback,
)
from app.bot.routers import drafts as drafts_router
from app.bot.routers import input_text, reports, transactions
from app.bot.states import EditStates
from app.domain.enums import DraftStatus, SpaceType
from app.models import Draft, Transaction, User
from app.services import SpaceService, TransactionService
from tests.integration.factories import make_onboarded_user, make_user
from tests.integration.test_drafts_transactions import category_named

pytestmark = pytest.mark.integration

_message_ids = iter(range(1000, 10**6))


@pytest.fixture
def ctx(i18n: I18n) -> Iterator[I18n]:
    with i18n.context(), i18n.use_locale("uz"):
        yield i18n


@pytest.fixture
def state() -> FSMContext:
    return FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=1, chat_id=1, user_id=1))


def make_message(text: str = "") -> MagicMock:
    message = MagicMock(spec=Message)
    message.text = text
    message.chat = SimpleNamespace(id=42)
    message.message_id = next(_message_ids)

    async def answer(*args: object, **kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(chat=SimpleNamespace(id=42), message_id=next(_message_ids))

    message.answer = AsyncMock(side_effect=answer)
    message.edit_text = AsyncMock()
    message.edit_reply_markup = AsyncMock()
    return message


def make_callback() -> MagicMock:
    callback = MagicMock(spec=CallbackQuery)
    callback.message = make_message()
    callback.answer = AsyncMock()
    return callback


def buttons(markup: InlineKeyboardMarkup) -> list[str]:
    return [b.text for row in markup.inline_keyboard for b in row]


async def send_text(session: AsyncSession, user: User, text: str, parser: AIParser) -> MagicMock:
    message = make_message(text)
    await input_text.on_text(message, user, session, parser)
    return message


async def last_draft(session: AsyncSession, user: User) -> Draft:
    from sqlalchemy import select

    return (
        await session.scalars(
            select(Draft).where(Draft.user_id == user.id).order_by(Draft.id.desc())
        )
    ).first()  # type: ignore[return-value]


# ------------------------------------------------------------------------- input
async def test_fast_path_card(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_onboarded_user(db_session)
    message = await send_text(db_session, user, "taksi 25k", AIParser(None, None))

    text = message.answer.await_args.args[0]
    assert "💸 <b>25 000 so'm</b>" in text
    assert "— 🚕 Transport\n" in text  # guessed from the word "taksi"
    assert "📍 taksi" in text
    assert "🕐 Bugun" in text
    assert "📂 Space: Shaxsiy (Shaxsiy)" in text
    assert buttons(message.answer.await_args.kwargs["reply_markup"]) == [
        "✅ Saqlash",
        "📂 Space",
        "🏷 Kategoriya",
        "✏️ Tahrirlash",
        "❌ Bekor",
    ]
    draft = await last_draft(db_session, user)
    assert draft.chat_id == 42
    assert draft.message_id is not None


async def test_without_llm_suggests_simple_format(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_onboarded_user(db_session)
    message = await send_text(db_session, user, "kecha evosda ovqatlandim", AIParser(None, None))
    text = message.answer.await_args.args[0]
    assert "oddiy xabarlarni" in text
    assert "<i>taksi 25k</i>" in text


async def test_llm_multiple_cards(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_onboarded_user(db_session)
    provider = FakeProvider(
        [
            LLMTransaction(kind="expense", amount="20000", currency="UZS", note="taksi"),
            LLMTransaction(kind="expense", amount="12", currency="USD", merchant="Starbucks"),
        ]
    )
    message = await send_text(
        db_session, user, "taksi 20k va starbucks 12$", AIParser(provider, None)
    )
    texts = [c.args[0] for c in message.answer.await_args_list]
    assert texts[0] == "2 ta yozuv topdim — har birini tasdiqlang:"
    assert "20 000 so'm" in texts[1]
    assert "12 USD" in texts[2]
    assert "Kurs kutilmoqda" in texts[2]


async def test_not_onboarded_and_viewer(db_session: AsyncSession, ctx: I18n) -> None:
    newcomer = await make_user(db_session)
    message = await send_text(db_session, newcomer, "taksi 25k", AIParser(None, None))
    assert "/start" in message.answer.await_args.args[0]


async def test_ai_error_and_not_understood_messages(db_session: AsyncSession, ctx: I18n) -> None:
    from app.ai.fake import FailingProvider

    user = await make_onboarded_user(db_session)
    message = await send_text(db_session, user, "nimadir bo'ldi", AIParser(FailingProvider(), None))
    assert "AI yordamchim" in message.answer.await_args.args[0]
    message = await send_text(db_session, user, "salom qalaysan", AIParser(FakeProvider(), None))
    assert "topa olmadim" in message.answer.await_args.args[0]


# ------------------------------------------------------------------------- card callbacks
async def test_save_undo_and_save_again(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_onboarded_user(db_session)
    await send_text(db_session, user, "obed 45 ming", AIParser(None, None))
    draft = await last_draft(db_session, user)

    callback = make_callback()
    await drafts_router.on_save(
        callback, DraftCallback(action=DraftAction.SAVE, draft_id=draft.id), user, db_session
    )
    text = callback.message.edit_text.await_args.args[0]
    assert text.startswith("✅ <b>Saqlandi</b>")
    assert "❓" not in text
    markup = callback.message.edit_text.await_args.kwargs["reply_markup"]
    assert buttons(markup) == ["↩️ Bekor qilish", "🔁 Takroriy qilish"]
    callback.answer.assert_awaited_once_with("✅ Saqlandi")
    assert draft.transaction_id is not None
    tx_id = draft.transaction_id

    callback = make_callback()
    await drafts_router.on_undo(
        callback, TxCallback(action=TxAction.UNDO, tx_id=tx_id), user, db_session
    )
    assert draft.status is DraftStatus.PENDING
    assert "✅ Saqlash" in buttons(callback.message.edit_text.await_args.kwargs["reply_markup"])
    tx = await db_session.get(Transaction, tx_id)
    assert tx is not None
    assert tx.deleted_at is not None

    # second tap on the old Undo button
    callback = make_callback()
    await drafts_router.on_undo(
        callback, TxCallback(action=TxAction.UNDO, tx_id=tx_id), user, db_session
    )
    assert callback.answer.await_args.kwargs["show_alert"] is True
    callback.message.edit_reply_markup.assert_awaited_once_with(reply_markup=None)


async def test_cancel_and_double_save(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_onboarded_user(db_session)
    await send_text(db_session, user, "non 8000", AIParser(None, None))
    draft = await last_draft(db_session, user)
    data = DraftCallback(action=DraftAction.CANCEL, draft_id=draft.id)

    callback = make_callback()
    await drafts_router.on_cancel(callback, data, user, db_session)
    assert callback.message.edit_text.await_args.args[0].startswith("❌ <b>Bekor qilindi</b>")

    callback = make_callback()
    await drafts_router.on_save(
        callback, DraftCallback(action=DraftAction.SAVE, draft_id=draft.id), user, db_session
    )
    callback.answer.assert_awaited_once_with(
        "Bu qoralama allaqachon ko'rib chiqilgan.", show_alert=True
    )


async def test_category_and_space_pickers(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_onboarded_user(db_session)
    await send_text(db_session, user, "taksi 25k", AIParser(None, None))
    draft = await last_draft(db_session, user)

    callback = make_callback()
    await drafts_router.on_space(
        callback, DraftCallback(action=DraftAction.SPACE, draft_id=draft.id), user, db_session
    )
    assert callback.answer.await_args.kwargs["show_alert"] is True  # only one space

    team = await SpaceService(db_session).create(user, name="Uy", space_type=SpaceType.TEAM)
    callback = make_callback()
    await drafts_router.on_space(
        callback, DraftCallback(action=DraftAction.SPACE, draft_id=draft.id), user, db_session
    )
    assert buttons(callback.message.edit_text.await_args.kwargs["reply_markup"]) == [
        "✅ Shaxsiy",
        "Uy",
        "⬅️ Orqaga",
    ]
    callback = make_callback()
    await drafts_router.on_pick(
        callback,
        DraftPickCallback(kind=PickKind.SPACE, draft_id=draft.id, value=team.id),
        user,
        db_session,
    )
    assert "📂 Space: Uy (Jamoa)" in callback.message.edit_text.await_args.args[0]

    callback = make_callback()
    await drafts_router.on_category(
        callback, DraftCallback(action=DraftAction.CATEGORY, draft_id=draft.id), user, db_session
    )
    labels = buttons(callback.message.edit_text.await_args.kwargs["reply_markup"])
    assert "✅ 🚕 Transport" in labels  # guessed from the text
    assert labels[-1] == "⬅️ Orqaga"

    transport = await category_named(db_session, team.id, "Transport")
    callback = make_callback()
    await drafts_router.on_pick(
        callback,
        DraftPickCallback(kind=PickKind.CATEGORY, draft_id=draft.id, value=transport),
        user,
        db_session,
    )
    text = callback.message.edit_text.await_args.args[0]
    assert "— 🚕 Transport" in text
    assert "❓" not in text


async def test_edit_amount_via_fsm(db_session: AsyncSession, ctx: I18n, state: FSMContext) -> None:
    user = await make_onboarded_user(db_session)
    await send_text(db_session, user, "taksi 25k", AIParser(None, None))
    draft = await last_draft(db_session, user)

    callback = make_callback()
    await drafts_router.on_edit(
        callback, DraftCallback(action=DraftAction.EDIT, draft_id=draft.id), user, db_session
    )
    assert buttons(callback.message.edit_text.await_args.kwargs["reply_markup"]) == [
        "💵 Summa",
        "📝 Izoh",
        "📅 Sana",
        "⬅️ Orqaga",
    ]
    callback = make_callback()
    await drafts_router.on_draft_field(
        callback,
        DraftCallback(action=DraftAction.AMOUNT, draft_id=draft.id),
        user,
        db_session,
        state,
    )
    assert await state.get_state() == EditStates.value.state
    assert "Yangi summani" in callback.message.answer.await_args.args[0]

    bot = MagicMock(spec=Bot)
    bot.edit_message_text = AsyncMock()
    bad = make_message("ko'p")
    await drafts_router.on_edit_value(bad, user, db_session, state, bot)
    assert "tushunmadim" in bad.answer.await_args.args[0]
    assert await state.get_state() == EditStates.value.state

    good = make_message("30k")
    await drafts_router.on_edit_value(good, user, db_session, state, bot)
    assert await state.get_state() is None
    edited = bot.edit_message_text.await_args
    assert "30 000 so'm" in edited.args[0]
    assert edited.kwargs["chat_id"] == 42
    good.answer.assert_awaited_once_with("✅ Yangilandi.")

    cancel = make_message("/cancel")
    await drafts_router.cmd_cancel(cancel, state)
    assert cancel.answer.await_args.args[0] == "Bekor qiladigan narsa yo'q."


# ------------------------------------------------------------------------- /last
async def test_last_open_edit_delete(
    db_session: AsyncSession, ctx: I18n, state: FSMContext
) -> None:
    user = await make_onboarded_user(db_session)
    message = make_message("/last")
    await transactions.cmd_last(message, user, db_session)
    assert "hali yozuvlar yo'q" in message.answer.await_args.args[0]

    await send_text(db_session, user, "evos 45k", AIParser(None, None))
    draft = await last_draft(db_session, user)
    saved = await TransactionService(db_session).create_from_draft(user, draft.id)

    message = make_message("/last")
    await transactions.cmd_last(message, user, db_session)
    assert "1. 🍔 <b>45 000 so'm</b> · evos" in message.answer.await_args.args[0]
    assert buttons(message.answer.await_args.kwargs["reply_markup"]) == ["1"]

    callback = make_callback()
    await transactions.on_open(
        callback, TxCallback(action=TxAction.OPEN, tx_id=saved.id), user, db_session, state
    )
    assert buttons(callback.message.edit_text.await_args.kwargs["reply_markup"]) == [
        "💵 Summa",
        "📝 Izoh",
        "📅 Sana",
        "🏷 Kategoriya",
        "🔁 Takroriy qilish",
        "🗑 O'chirish",
        "⬅️ Orqaga",
    ]

    callback = make_callback()
    await transactions.on_tx_category(
        callback, TxCallback(action=TxAction.CATEGORY, tx_id=saved.id), user, db_session
    )
    cafe = await category_named(db_session, user.active_space_id or 0, "Cafes & restaurants")
    callback = make_callback()
    await transactions.on_tx_category_pick(
        callback, TxCategoryCallback(tx_id=saved.id, category_id=cafe), user, db_session
    )
    assert "🍔 Kafe va restoran" in callback.message.edit_text.await_args.args[0]

    callback = make_callback()
    await transactions.on_tx_field(
        callback, TxCallback(action=TxAction.NOTE, tx_id=saved.id), user, db_session, state
    )
    bot = MagicMock(spec=Bot)
    bot.edit_message_text = AsyncMock()
    await drafts_router.on_edit_value(make_message("ish obedi"), user, db_session, state, bot)
    assert "📝 ish obedi" in bot.edit_message_text.await_args.args[0]

    callback = make_callback()
    await transactions.on_delete(
        callback, TxCallback(action=TxAction.DELETE, tx_id=saved.id), user, db_session
    )
    assert "o'chirilsinmi" in callback.message.edit_text.await_args.args[0]
    callback = make_callback()
    await transactions.on_delete_confirm(
        callback, TxCallback(action=TxAction.DELETE_CONFIRM, tx_id=saved.id), user, db_session
    )
    callback.answer.assert_awaited_once_with("🗑 O'chirildi")
    assert "hali yozuvlar yo'q" in callback.message.edit_text.await_args.args[0]


# ------------------------------------------------------------------------- reports
async def test_reports(db_session: AsyncSession, i18n: I18n) -> None:
    user = await make_onboarded_user(db_session, language_code="en")
    with i18n.context(), i18n.use_locale("en"):
        await send_text(db_session, user, "evos 45k", AIParser(None, None))
        draft = await last_draft(db_session, user)
        await TransactionService(db_session).create_from_draft(user, draft.id)

        for handler, title in (
            (reports.cmd_today, "Today"),
            (reports.cmd_week, "This week"),
            (reports.cmd_month, "This month"),
        ):
            message = make_message()
            await handler(message, user, db_session)
            text = message.answer.await_args.args[0]
            assert f"📊 <b>{title}</b>" in text
            assert "💸 Expenses: <b>45 000 UZS</b>" in text
            assert "🍔 Cafes &amp; restaurants — 45 000 UZS (100%)" in text
            assert "1. evos — 45 000 UZS" in text

        newcomer = await make_user(db_session)
        message = make_message()
        await reports.cmd_today(message, newcomer, db_session)
        assert "/start" in message.answer.await_args.args[0]
