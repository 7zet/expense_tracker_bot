"""CSV export and account deletion (real Postgres / Redis)."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock

import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.utils.i18n import I18n
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import DeleteMeCallback, DeleteMeStep, ExportCallback
from app.bot.cards import report_text
from app.bot.notify import AfterCommit
from app.bot.routers import delete_me, transactions
from app.bot.routers import export as export_router
from app.bot.states import BudgetStates
from app.bot.user_keys import clear_user_keys
from app.domain.enums import RecurringFrequency, Role, Source
from app.domain.export import ExportPeriod
from app.domain.periods import Period
from app.models import (
    Budget,
    Draft,
    Invite,
    Membership,
    RawInput,
    RecurringRule,
    Space,
    SpaceHint,
    Transaction,
    User,
)
from app.services import (
    AccountService,
    BudgetService,
    ExportService,
    InviteService,
    RecurringService,
    ReportService,
    TransactionService,
)
from app.services import export as export_service
from app.services.account import AccountDeletionBlockedError
from app.services.drafts import user_tz
from app.services.errors import NotFoundError
from app.services.export import HEADER, ExportTooLargeError
from tests.integration.factories import make_onboarded_user
from tests.integration.test_api import auth, client, save
from tests.integration.test_drafts_transactions import parsed
from tests.integration.test_phase2_handlers import buttons, make_callback, make_message
from tests.integration.test_phase4_handlers import (
    last_markup,
    last_text,
    make_bot,
    sent_to,
    shared_space,
)

__all__ = ["client"]  # the API client fixture

pytestmark = pytest.mark.integration

ALL = ExportPeriod.ALL


@pytest.fixture
def en_ctx(i18n: I18n) -> Iterator[I18n]:
    with i18n.context(), i18n.use_locale("en"):
        yield i18n


@pytest.fixture
def state() -> FSMContext:
    return FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=1, chat_id=1, user_id=1))


def rows_of(content: bytes) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline="")))


# ============================================================================ export
async def test_export_content(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session, first_name="Али")
    space_id = user.active_space_id or 0
    at = datetime(2026, 12, 1, 20, 30, tzinfo=UTC)  # already the 2nd in Tashkent
    tx_id = await save(
        db_session, user, amount="45000.5", at=at, category="Transport", merchant="=cmd|'x',\"q\""
    )
    tx = await db_session.get(Transaction, tx_id)
    assert tx is not None
    tx.note = "bir\nikki"
    await save(db_session, user, amount="3.5", currency="USD", at=at + timedelta(days=1))
    gone = await save(db_session, user, amount="1")
    await TransactionService(db_session).delete(user, gone)

    export = await ExportService(db_session).export_csv(user, space_id, ALL)
    assert export.content.startswith(b"\xef\xbb\xbfid,date,type,amount,")
    assert export.filename.endswith(".csv")
    first, second = sorted(rows_of(export.content), key=lambda r: r["date"])
    assert tuple(first) == HEADER
    assert first["date"] == "2026-12-02T01:30:00+05:00"
    assert first["amount"] == first["base_amount"] == "45000.50"
    assert (first["fx_rate"], first["fx_source"]) == ("1", "same_currency")
    assert first["category"] == "Transport"
    assert first["merchant"] == "'=cmd|'x',\"q\""  # quoted and not a formula
    assert first["note"] == "bir\nikki"
    assert (first["author"], first["source"], first["type"]) == ("Али", "text", "expense")
    assert (second["amount"], second["currency"]) == ("3.50", "USD")
    assert second["base_amount"] == second["fx_rate"] == second["fx_date"] == ""  # rate pending


async def test_export_periods_and_category_language(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session, language_code="uz")
    space_id = user.active_space_id or 0
    now = datetime.now(UTC)
    await save(db_session, user, at=now, category="Groceries")
    await save(db_session, user, at=now - timedelta(days=400))
    service = ExportService(db_session)
    month = await service.export_csv(user, space_id, ExportPeriod.THIS_MONTH)
    assert month.rows == 1
    assert rows_of(month.content)[0]["category"] not in ("", "Groceries")  # the Uzbek name
    assert (await service.export_csv(user, space_id, ALL)).rows == 2


async def test_export_permissions_and_size_guard(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    space, owner, u = await shared_space(db_session, {"Vic": Role.VIEWER})
    await save(db_session, owner, space_id=space.id)
    await save(db_session, owner, space_id=space.id)
    service = ExportService(db_session)
    export = await service.export_csv(u["Vic"], space.id, ALL)  # viewers may read
    assert [r["author"] for r in rows_of(export.content)] == ["Owner", "Owner"]
    stranger = await make_onboarded_user(db_session)
    with pytest.raises(NotFoundError):
        await service.export_csv(stranger, space.id, ALL)

    monkeypatch.setattr(export_service, "MAX_BYTES", 10)
    with pytest.raises(ExportTooLargeError):
        await service.export_csv(owner, space.id, ALL)
    monkeypatch.setattr(export_service, "MAX_ROWS", 1)
    with pytest.raises(ExportTooLargeError):
        await service.export_csv(owner, space.id, ALL)


async def test_export_dialog(db_session: AsyncSession, en_ctx: I18n) -> None:
    space, owner, _u = await shared_space(db_session, {})
    message = make_message("/export")
    await export_router.cmd_export(message, owner, db_session)
    assert "Which space?" in last_text(message.answer)
    callback = make_callback()
    await export_router.on_space(callback, ExportCallback(space_id=space.id), owner, db_session)
    assert buttons(last_markup(callback.message.edit_text))[:4] == [
        "This month",
        "Last month",
        "This year",
        "All time",
    ]
    data = ExportCallback(space_id=space.id, period=ALL)
    empty = make_callback()
    await export_router.on_period(empty, data, owner, db_session)
    assert "No records" in empty.answer.await_args.args[0]
    await save(db_session, owner, space_id=space.id)
    callback = make_callback()
    callback.message.answer_document = AsyncMock()
    await export_router.on_period(callback, data, owner, db_session)
    call = callback.message.answer_document.await_args
    assert call.args[0].data.startswith(b"\xef\xbb\xbf")
    assert "records: 1" in call.kwargs["caption"]


# ============================================================================ /delete_me
async def count(session: AsyncSession, model: Any, *where: Any) -> int:
    return await session.scalar(select(func.count()).select_from(model).where(*where)) or 0


async def test_blocked_while_owning_a_shared_space(
    db_session: AsyncSession, en_ctx: I18n, state: FSMContext
) -> None:
    _space, owner, _u = await shared_space(db_session, {"Max": Role.MEMBER})
    with pytest.raises(AccountDeletionBlockedError):
        await AccountService(db_session).delete(owner)
    message = make_message("/delete_me")
    await delete_me.cmd_delete_me(message, owner, db_session, state)
    assert "• Home" in last_text(message.answer)
    assert "reply_markup" not in message.answer.await_args.kwargs
    # Someone joined between the question and the last tap: still refused.
    callback = make_callback()
    await delete_me.on_confirm(callback, owner, db_session, state)
    assert "Transfer the ownership" in last_text(callback.message.edit_text)
    assert await count(db_session, User, User.id == owner.id) == 1


async def test_delete_everything_but_anonymized_shared_records(
    client: AsyncClient, db_session: AsyncSession, en_ctx: I18n
) -> None:
    space, owner, u = await shared_space(db_session, {"Max": Role.ADMIN})
    user = u["Max"]
    user_id, personal = user.id, user.active_space_id or 0
    kept = await save(db_session, user, amount="7000", merchant="Evos", space_id=space.id)
    purged = await save(db_session, user, amount="8000", space_id=space.id)
    await TransactionService(db_session).delete(user, purged)
    own = await save(db_session, user, amount="9000")
    await BudgetService(db_session).set_limit(user, personal, None, "10k")
    await BudgetService(db_session).set_limit(user, space.id, None, "10k")
    rules = RecurringService(db_session)
    for tx_id in (kept, own):
        await rules.create_from_transaction(user, tx_id, RecurringFrequency.MONTHLY, 1)
    await InviteService(db_session).create(user, space.id)
    await TransactionService(db_session).drafts.create(
        user, parsed(), space_id=personal, source=Source.TEXT
    )

    raw = RawInput(user_id=user_id, source=Source.VOICE, text="what I said")
    db_session.add(raw)
    await db_session.flush()
    linked = await db_session.get(Transaction, kept)
    assert linked is not None
    linked.raw_input_id = raw.id  # the kept record must not keep the transcript
    await db_session.flush()

    plan = await AccountService(db_session).delete(user)
    assert [s.id for s in plan.deleted] == [personal]
    assert [s.id for s in plan.left] == [space.id]
    assert plan.kept_records == 1
    db_session.expunge_all()

    for model, where in (
        (User, User.id == user_id),
        (Space, Space.id == personal),
        (Membership, Membership.user_id == user_id),
        (Draft, Draft.user_id == user_id),
        (RawInput, RawInput.user_id == user_id),
        (SpaceHint, SpaceHint.user_id == user_id),
        (RecurringRule, RecurringRule.created_by == user_id),
        (Invite, Invite.created_by == user_id),
        (Budget, Budget.space_id == personal),
        (Transaction, Transaction.id.in_((own, purged))),
    ):
        assert await count(db_session, model, where) == 0, model.__name__
    assert await count(db_session, Budget, Budget.space_id == space.id) == 1  # the group's

    record = await db_session.get(Transaction, kept)
    assert record is not None
    assert record.created_by is None
    assert record.raw_input_id is None
    assert record.base_amount_minor == 700_000

    # Every reader copes with a missing author.
    boss = await db_session.get(User, owner.id)
    assert boss is not None
    boss.active_space_id = space.id
    await db_session.flush()
    message = make_message("/last")
    await transactions.cmd_last(message, boss, db_session)
    assert "Evos" in last_text(message.answer)
    report = await ReportService(db_session).build(boss, Period.MONTH, space_id=space.id)
    assert "👤 a former member — 7 000" in report_text(report, boss.language, user_tz(boss))
    export = await ExportService(db_session).export_csv(boss, space.id, ALL)
    assert [r["author"] for r in rows_of(export.content)] == ["deleted user"]
    page = await client.get(f"/api/transactions?space_id={space.id}", headers=auth(boss))
    assert page.status_code == 200
    assert page.json()["items"][0]["id"] == kept
    summary = await client.get(f"/api/spaces/{space.id}/summary", headers=auth(boss))
    assert summary.json()["expense_minor"] == "700000"
    view = await TransactionService(db_session).set_note(boss, kept, "still editable")
    assert view.transaction.note == "still editable"


async def test_two_step_dialog(
    db_session: AsyncSession, en_ctx: I18n, state: FSMContext, redis: Redis
) -> None:
    user = await make_onboarded_user(db_session, language_code="en")
    user_id, tg_id = user.id, user.tg_id
    await state.set_state(BudgetStates.amount)
    message = make_message("/delete_me")
    await delete_me.cmd_delete_me(message, user, db_session, state)
    assert "Delete your account?" in last_text(message.answer)
    assert "• Shaxsiy" in last_text(message.answer)
    callback = make_callback()
    await delete_me.on_cancel(callback)
    assert "Nothing was deleted" in last_text(callback.message.edit_text)

    callback = make_callback()
    await delete_me.on_ask(callback, user, db_session)
    assert "Are you sure?" in last_text(callback.message.edit_text)
    data = last_markup(callback.message.edit_text).inline_keyboard[1][0].callback_data or ""
    assert DeleteMeCallback.unpack(data).step is DeleteMeStep.CONFIRM

    await state.update_data(secret="x")
    bot, hooks = make_bot(), AfterCommit()
    await delete_me.on_confirm(
        make_callback(), user, db_session, state, bot=bot, redis=redis, after_commit=hooks
    )
    bot.send_message.assert_not_awaited()  # only after the commit
    assert await count(db_session, User, User.id == user_id) == 0
    await hooks.run()
    assert "Your data has been deleted" in sent_to(bot)[tg_id]
    assert await state.get_data() == {}


async def test_clear_user_keys_is_exact(redis: Redis) -> None:
    from app.ai.rate_limit import KEY_PREFIX as RATE
    from app.bot.forward_batch import KEY_PREFIX as FORWARD

    mine = [f"{RATE}:llm:60:60:1", f"{RATE}:stt:60:86400:1", f"{FORWARD}:60:queue"]
    # These scopes count per Telegram id (here 777), the others per internal id (60).
    mine += [f"{RATE}:api:777:60:1", f"{RATE}:bot:777:60:1", f"{RATE}:bot:777:notice"]
    other = [f"{RATE}:llm:7:60:1", f"{RATE}:llm:160:60:1", f"{FORWARD}:160:queue"]
    other += [f"{RATE}:api:60:60:1", f"{RATE}:llm:777:60:1"]
    for key in (*mine, *other):
        await redis.set(key, "1", ex=60)
    assert await clear_user_keys(redis, 60, 777) == 6
    assert await redis.exists(*mine) == 0
    assert await redis.exists(*other) == 5
