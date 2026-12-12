"""Budgets: limits, progress, 80 % / 100 % warnings (real Postgres)."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock

import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.utils.i18n import I18n
from httpx import AsyncClient
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.ai.parser import AIParser
from app.bot.callbacks import BudgetAction, BudgetCallback, DraftAction, DraftCallback
from app.bot.notify import AfterCommit
from app.bot.routers import budgets as budgets_router
from app.bot.routers import drafts as drafts_router
from app.bot.routers import reports
from app.domain.enums import Role, TransactionKind
from app.domain.permissions import PermissionDeniedError
from app.models import Budget, BudgetAlert, Space, User
from app.services import BudgetService, BudgetWarning, SpaceService, TransactionService
from app.services.errors import InvalidInputError, NotFoundError, SpaceArchivedError
from tests.integration.factories import make_onboarded_user
from tests.integration.test_api import auth, client, save
from tests.integration.test_drafts_transactions import category_named
from tests.integration.test_phase2_handlers import (
    buttons,
    last_draft,
    make_callback,
    make_message,
    send_text,
)
from tests.integration.test_phase4_handlers import (
    last_markup,
    last_text,
    make_bot,
    sent_to,
    shared_space,
)

__all__ = ["client"]  # the API client fixture

pytestmark = pytest.mark.integration


@pytest.fixture
def en_ctx(i18n: I18n) -> Iterator[I18n]:
    with i18n.context(), i18n.use_locale("en"):
        yield i18n


@pytest.fixture
def state() -> FSMContext:
    return FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=1, chat_id=1, user_id=1))


async def spend(session: AsyncSession, user: User, amount: str, **kwargs: Any) -> list[int]:
    """Save a record and return the thresholds it crossed."""
    return [w.threshold for w in await warnings(session, user, amount, **kwargs)]


async def warnings(
    session: AsyncSession, user: User, amount: str, **kwargs: Any
) -> list[BudgetWarning]:
    kwargs.setdefault("at", datetime.now(UTC))
    tx_id = await save(session, user, amount=amount, **kwargs)
    view = await TransactionService(session).get(user, tx_id)
    return await BudgetService(session).check_after_save(view, user)


# -------------------------------------------------------------------------- warnings
async def test_thresholds_warn_once_per_month(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    service = BudgetService(db_session)
    progress = await service.set_limit(user, user.active_space_id or 0, None, "100k")
    assert (progress.limit_minor, progress.spent_minor) == (10_000_000, 0)

    assert await spend(db_session, user, "79999") == []
    assert await spend(db_session, user, "1") == [80]
    assert await spend(db_session, user, "10000") == []  # 90 %: already warned
    assert await spend(db_session, user, "10000") == [100]
    assert await spend(db_session, user, "50000") == []

    overview = await service.overview(user)
    assert overview.total is not None
    assert overview.total.percent == 150
    assert overview.total.remaining_minor == -5_000_000


async def test_one_record_over_everything_sends_one_warning(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    await BudgetService(db_session).set_limit(user, user.active_space_id or 0, None, "100k")
    assert await spend(db_session, user, "200000") == [100]
    assert await spend(db_session, user, "1000") == []  # 80 % is not sent afterwards


async def test_next_month_starts_from_zero(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    await BudgetService(db_session).set_limit(user, user.active_space_id or 0, None, "100k")
    assert await spend(db_session, user, "100000") == [100]

    later = datetime.now(UTC) + timedelta(days=32)
    tx_id = await save(db_session, user, amount="85000", at=later)
    view = await TransactionService(db_session).get(user, tx_id)
    service = BudgetService(db_session, clock=lambda: later)
    [warning] = await service.check_after_save(view, user)
    assert (warning.threshold, warning.progress.spent_minor) == (80, 8_500_000)


async def test_category_budget_counts_only_its_category(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    space_id = user.active_space_id or 0
    service = BudgetService(db_session)
    transport = await category_named(db_session, space_id, "Transport")
    await service.set_limit(user, space_id, transport, "50 ming")
    await service.set_limit(user, space_id, None, "1 mln")

    assert await spend(db_session, user, "500000", category="Groceries") == []
    assert await spend(db_session, user, "45000", category="Transport") == [80]
    [warning] = await warnings(db_session, user, "300000", category="Groceries")
    assert warning.progress.category is None  # the space-wide one: 845 000 of 1 mln

    overview = await service.overview(user)
    assert [i.spent_minor for i in overview.by_category] == [4_500_000]


async def test_records_that_never_warn(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    await BudgetService(db_session).set_limit(user, user.active_space_id or 0, None, "10k")
    old = datetime.now(UTC) - timedelta(days=40)
    assert await spend(db_session, user, "20000", at=old) == []
    assert await spend(db_session, user, "20000", kind=TransactionKind.INCOME) == []
    assert await spend(db_session, user, "100", currency="USD") == []  # no rate yet
    overview = await BudgetService(db_session).overview(user)
    assert overview.pending_fx == 1
    assert overview.items[0].spent_minor == 0


async def test_changed_limit_is_checked_again(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    space_id = user.active_space_id or 0
    service = BudgetService(db_session)
    await service.set_limit(user, space_id, None, "100k")
    assert await spend(db_session, user, "80000") == [80]
    await service.set_limit(user, space_id, None, "100k")  # the same limit: nothing changes
    assert await spend(db_session, user, "1000") == []
    await service.set_limit(user, space_id, None, "101k")
    assert await spend(db_session, user, "1000") == [80]
    assert await db_session.scalar(select(func.count()).select_from(Budget)) == 1


async def test_concurrent_saves_warn_exactly_once(db_engine: AsyncEngine) -> None:
    """Two members save at the same moment on separate connections. Neither record crosses
    80 % alone; together they do, and exactly one of the two saves reports it."""
    async with AsyncSession(db_engine, expire_on_commit=False) as session:
        owner = await make_onboarded_user(session, first_name="Racer")
        space_id = owner.active_space_id or 0
        await BudgetService(session).set_limit(owner, space_id, None, "100k")
        await session.commit()

    inserted = asyncio.Barrier(2)

    async def worker() -> list[int]:
        async with AsyncSession(db_engine, expire_on_commit=False) as session:
            user = await session.get(User, owner.id)
            assert user is not None
            tx_id = await save(session, user, amount="45000", at=datetime.now(UTC))
            view = await TransactionService(session).get(user, tx_id)
            await inserted.wait()  # both records exist, neither is committed
            result = await BudgetService(session).check_after_save(view, user)
            await session.commit()
            return [w.threshold for w in result]

    try:
        results = await asyncio.wait_for(asyncio.gather(worker(), worker()), timeout=20)
        assert sorted(results) == [[], [80]]
        async with AsyncSession(db_engine) as session:
            alerts = (await session.scalars(select(BudgetAlert.threshold))).all()
            assert list(alerts) == [80]
    finally:
        async with AsyncSession(db_engine) as session:
            await session.execute(delete(Space).where(Space.owner_id == owner.id))
            await session.execute(delete(User).where(User.id == owner.id))
            await session.commit()


async def test_recipients_are_author_and_unmuted_managers(db_session: AsyncSession) -> None:
    space, owner, u = await shared_space(
        db_session, {"Ann": Role.ADMIN, "Max": Role.MEMBER, "Moe": Role.MEMBER, "Amy": Role.ADMIN}
    )
    await BudgetService(db_session).set_limit(owner, space.id, None, "10k")
    await SpaceService(db_session).set_muted(u["Amy"], space.id, True)
    await SpaceService(db_session).set_muted(u["Max"], space.id, True)
    [warning] = await warnings(db_session, u["Max"], "9000", space_id=space.id)
    assert {r.id for r in warning.recipients} == {owner.id, u["Ann"].id, u["Max"].id}


# -------------------------------------------------------------------------- rules
async def test_limit_input_and_permissions(db_session: AsyncSession) -> None:
    space, owner, u = await shared_space(db_session, {"Ann": Role.ADMIN, "Max": Role.MEMBER})
    service = BudgetService(db_session)
    for text in ("100$", "abc", "0", "999999999999999999"):
        with pytest.raises(InvalidInputError):
            await service.set_limit(owner, space.id, None, text)
    salary = await category_named(db_session, space.id, "Salary")  # an income category
    stranger = await make_onboarded_user(db_session)
    foreign = await category_named(db_session, stranger.active_space_id or 0, "Groceries")
    for category_id in (salary, foreign):
        with pytest.raises(NotFoundError):
            await service.set_limit(owner, space.id, category_id, "10k")

    budget = (await service.set_limit(u["Ann"], space.id, None, "10k")).budget
    with pytest.raises(PermissionDeniedError):
        await service.set_limit(u["Max"], space.id, None, "10k")
    with pytest.raises(PermissionDeniedError):
        await service.remove(u["Max"], budget.id)
    assert not (await service.overview(u["Max"], space.id)).can_manage  # but may look

    with pytest.raises(NotFoundError):
        await service.overview(stranger, space.id)
    with pytest.raises(NotFoundError):
        await service.remove(stranger, budget.id)

    await service.remove(u["Ann"], budget.id)
    with pytest.raises(NotFoundError):
        await service.remove(owner, budget.id)
    await SpaceService(db_session).archive(owner, space.id)
    with pytest.raises(SpaceArchivedError):
        await service.set_limit(owner, space.id, None, "10k")


async def test_changing_the_base_currency_drops_budgets(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    space_id = user.active_space_id or 0
    await BudgetService(db_session).set_limit(user, space_id, None, "10k")
    await SpaceService(db_session).set_base_currency(user, space_id, "USD")
    assert (await BudgetService(db_session).overview(user)).items == []
    progress = await BudgetService(db_session).set_limit(user, space_id, None, "200")
    assert (progress.limit_minor, progress.currency) == (20_000, "USD")


# -------------------------------------------------------------------------- bot
async def test_budget_screens(db_session: AsyncSession, en_ctx: I18n, state: FSMContext) -> None:
    user = await make_onboarded_user(db_session, language_code="en")
    space_id = user.active_space_id or 0
    message = make_message("/budget")
    await budgets_router.cmd_budget(message, user, db_session, state)
    assert "No budget is set" in last_text(message.answer)
    assert buttons(last_markup(message.answer)) == ["🎯 Set the space budget", "🏷 Category budget"]

    callback = make_callback()
    await budgets_router.on_categories(
        callback,
        BudgetCallback(action=BudgetAction.CATEGORIES, space_id=space_id),
        user,
        db_session,
    )
    assert any("Transport" in b for b in buttons(last_markup(callback.message.edit_text)))

    transport = await category_named(db_session, space_id, "Transport")
    for ref, text in ((0, "2 mln"), (transport, "300k")):
        callback = make_callback()
        await budgets_router.on_set(
            callback,
            BudgetCallback(action=BudgetAction.SET, space_id=space_id, ref=ref),
            user,
            db_session,
            state,
        )
        assert "Send the monthly limit" in last_text(callback.message.answer)
        bad = make_message("a lot")
        await budgets_router.on_amount(bad, user, db_session, state)
        assert "didn't understand" in last_text(bad.answer)
        assert await state.get_state() is not None
        good = make_message(text)
        await budgets_router.on_amount(good, user, db_session, state)
        assert "Budget saved" in last_text(good.answer)
        assert await state.get_state() is None
    assert "2 000 000" in last_text(good.answer)
    assert "300 000" in last_text(good.answer)

    callback = make_callback()
    await budgets_router.on_remove_pick(
        callback,
        BudgetCallback(action=BudgetAction.REMOVE_PICK, space_id=space_id),
        user,
        db_session,
    )
    markup = last_markup(callback.message.edit_text)
    assert len(buttons(markup)) == 3
    data = BudgetCallback.unpack(markup.inline_keyboard[0][0].callback_data or "")
    callback = make_callback()
    await budgets_router.on_remove(callback, data, user, db_session)
    assert "2 000 000" not in last_text(callback.message.edit_text)


async def test_save_button_sends_the_warning_after_commit(
    db_session: AsyncSession, en_ctx: I18n
) -> None:
    user = await make_onboarded_user(db_session, language_code="en")
    await BudgetService(db_session).set_limit(user, user.active_space_id or 0, None, "100k")
    await send_text(db_session, user, "taksi 85k", AIParser(None, None))
    draft = await last_draft(db_session, user)
    bot: MagicMock = make_bot()
    hooks = AfterCommit()
    await drafts_router.on_save(
        make_callback(),
        DraftCallback(action=DraftAction.SAVE, draft_id=draft.id),
        user,
        db_session,
        bot=bot,
        i18n=en_ctx,
        after_commit=hooks,
    )
    bot.send_message.assert_not_awaited()
    await hooks.run()
    text = sent_to(bot)[user.tg_id]
    assert "80% of the monthly budget is spent" in text
    assert "85 000" in text
    assert "Left: 15 000" in text

    message = make_message("/month")
    await reports.cmd_month(message, user, db_session)
    assert "🟡 🎯 Whole space — 85 000" in last_text(message.answer)


async def test_summary_api_has_progress(client: AsyncClient, db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    space_id = user.active_space_id or 0
    service = BudgetService(db_session)
    transport = await category_named(db_session, space_id, "Transport")
    await service.set_limit(user, space_id, None, "100k")
    await service.set_limit(user, space_id, transport, "50k")
    await save(db_session, user, amount="25000", category="Transport", at=datetime.now(UTC))
    body = (await client.get(f"/api/spaces/{space_id}/summary", headers=auth(user))).json()
    assert body["budget"] == {
        "limit_minor": "10000000",
        "spent_minor": "2500000",
        "currency": "UZS",
    }
    [item] = body["category_budgets"]
    assert (item["limit_minor"], item["spent_minor"]) == ("5000000", "2500000")
    assert item["category"]["name_en"] == "Transport"
