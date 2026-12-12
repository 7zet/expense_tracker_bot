"""Recurring rules: creation, the due-date cron, pausing, permissions (real Postgres)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock

import pytest
from aiogram.utils.i18n import I18n
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.bot.callbacks import (
    RecurringAction,
    RecurringCallback,
    RecurringScheduleCallback,
    TxAction,
    TxCallback,
)
from app.bot.routers import recurring as router
from app.domain.enums import (
    DraftStatus,
    RecurringFrequency,
    RecurringPauseReason,
    Role,
    Source,
)
from app.domain.permissions import PermissionDeniedError
from app.models import Draft, RecurringRule, Space, User
from app.services import (
    DraftService,
    RecurringService,
    SpaceService,
    TransactionService,
)
from app.services.errors import InvalidInputError, NotFoundError, SpaceArchivedError
from app.workers import jobs
from tests.integration.factories import make_onboarded_user
from tests.integration.test_api import save
from tests.integration.test_drafts_transactions import Clock
from tests.integration.test_phase2_handlers import buttons, make_callback, make_message
from tests.integration.test_phase4_handlers import last_markup, last_text, make_bot, shared_space

pytestmark = pytest.mark.integration

MONTHLY, WEEKLY = RecurringFrequency.MONTHLY, RecurringFrequency.WEEKLY
START = datetime(2027, 1, 31, 12, 0, tzinfo=UTC)  # 17:00 in Tashkent: today's 09:00 is over


@pytest.fixture
def en_ctx(i18n: I18n) -> Iterator[I18n]:
    with i18n.context(), i18n.use_locale("en"):
        yield i18n


async def make_rule(
    session: AsyncSession,
    user: User,
    *,
    clock: Clock | None = None,
    day: int = 31,
    space_id: int | None = None,
) -> RecurringRule:
    tx_id = await save(
        session, user, amount="1500000", merchant="Ijara", category="Transport", space_id=space_id
    )
    service = RecurringService(session, clock=clock or Clock(START))
    return (await service.create_from_transaction(user, tx_id, MONTHLY, day)).rule


async def drafts_of(session: AsyncSession, user: User) -> list[Draft]:
    stmt = select(Draft).where(Draft.user_id == user.id, Draft.source == Source.RECURRING)
    return list((await session.scalars(stmt)).all())


# --------------------------------------------------------------------------- cron
async def test_due_rule_creates_one_draft_per_due_date(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    clock = Clock(START)
    rule = await make_rule(db_session, user, clock=clock)
    assert rule.next_run_at == datetime(2027, 2, 28, 4, 0, tzinfo=UTC)  # the last day of February

    service = RecurringService(db_session, clock=clock)
    clock.now = datetime(2027, 2, 28, 3, 59, tzinfo=UTC)
    assert await service.run_due() == []
    clock.now = datetime(2027, 2, 28, 4, 1, tzinfo=UTC)
    [due] = await service.run_due()
    assert (due.user.id, due.rule_id) == (user.id, rule.id)
    assert await service.run_due() == []  # the next cron tick does nothing
    assert rule.next_run_at == datetime(2027, 3, 31, 4, 0, tzinfo=UTC)
    assert rule.last_run_at == clock.now

    view = await DraftService(db_session, clock=clock).get_pending_view(user, due.draft_id)
    assert view.draft.status is DraftStatus.PENDING  # a draft, never a saved record
    assert view.payload.merchant == "Ijara"
    assert view.payload.amount == 1_500_000
    assert view.category is not None
    assert view.category.name_en == "Transport"
    assert view.space.id == user.active_space_id


async def test_missed_dates_are_not_replayed(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    clock = Clock(START)
    rule = await make_rule(db_session, user, clock=clock, day=5)
    clock.now = datetime(2027, 6, 20, 12, 0, tzinfo=UTC)
    service = RecurringService(db_session, clock=clock)
    assert len(await service.run_due()) == 1
    assert rule.next_run_at == datetime(2027, 7, 5, 4, 0, tzinfo=UTC)


async def test_concurrent_workers_create_one_draft(db_engine: AsyncEngine) -> None:
    clock = Clock(START)
    async with AsyncSession(db_engine, expire_on_commit=False) as session:
        user = await make_onboarded_user(session)
        rule = await make_rule(session, user, clock=clock)
        await session.commit()
    clock.now = rule.next_run_at + timedelta(minutes=1)

    async def worker() -> int:
        async with AsyncSession(db_engine, expire_on_commit=False) as session:
            created = await RecurringService(session, clock=clock).run_due()
            await session.commit()
            return len([d for d in created if d.rule_id == rule.id])

    try:
        assert sum(await asyncio.gather(*(worker() for _ in range(4)))) == 1
        async with AsyncSession(db_engine) as session:
            assert len(await drafts_of(session, user)) == 1
    finally:
        async with AsyncSession(db_engine) as session:
            await session.execute(delete(Space).where(Space.owner_id == user.id))
            await session.execute(delete(User).where(User.id == user.id))
            await session.commit()


async def test_one_broken_rule_does_not_stop_the_others(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = await make_onboarded_user(db_session)
    clock = Clock(START)
    bad = await make_rule(db_session, user, clock=clock)
    good = await make_rule(db_session, user, clock=clock)
    clock.now = bad.next_run_at
    service = RecurringService(db_session, clock=clock)
    original = service._draft_for

    async def flaky(rule: RecurringRule, now: datetime) -> Any:
        if rule.id == bad.id:
            raise RuntimeError("boom")
        return await original(rule, now)

    monkeypatch.setattr(service, "_draft_for", flaky)
    assert [d.rule_id for d in await service.run_due()] == [good.id]
    await db_session.refresh(bad)
    assert bad.active
    assert bad.next_run_at == clock.now + timedelta(hours=1)  # retried, not lost


async def test_cron_sends_the_card_in_the_creators_language(
    db_session: AsyncSession, i18n: I18n
) -> None:
    user = await make_onboarded_user(db_session, language_code="en")
    rule = await make_rule(db_session, user)
    rule.next_run_at = datetime.now(UTC) - timedelta(minutes=1)
    await db_session.flush()

    class NoFx:
        def service(self, session: AsyncSession) -> None:
            return None

    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield db_session

    ctx: dict[str, Any] = {"session_factory": factory, "i18n": i18n, "fx": NoFx(), "bot": None}
    assert await jobs.create_recurring_drafts(ctx) == {"drafts": 0, "delivered": 0}
    assert await drafts_of(db_session, user) == []  # no bot token: the rule stays due

    bot = make_bot()
    bot.send_message = AsyncMock(return_value=make_message())
    ctx["bot"] = bot
    assert await jobs.create_recurring_drafts(ctx) == {"drafts": 1, "delivered": 1}
    call = bot.send_message.await_args
    assert user.tg_id in (*call.args, *call.kwargs.values())
    text = next(a for a in (*call.args, *call.kwargs.values()) if isinstance(a, str))
    assert "1 500 000" in text
    assert "🔁" in text
    assert "✅ Save" in buttons(call.kwargs["reply_markup"])
    assert await jobs.create_recurring_drafts(ctx) == {"drafts": 0, "delivered": 0}


# --------------------------------------------------------------------------- pausing
async def test_pause_resume_delete(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    clock = Clock(START)
    rule = await make_rule(db_session, user, clock=clock)
    service = RecurringService(db_session, clock=clock)
    await service.pause(user, rule.id)
    clock.now = datetime(2027, 3, 10, tzinfo=UTC)
    assert await service.run_due() == []
    await service.resume(user, rule.id)
    assert rule.next_run_at == datetime(2027, 3, 31, 4, 0, tzinfo=UTC)
    assert await service.run_due() == []
    await service.delete(user, rule.id)
    with pytest.raises(NotFoundError):
        await service.get(user, rule.id)


@pytest.mark.parametrize(
    "reason",
    [
        RecurringPauseReason.LEFT_SPACE,
        RecurringPauseReason.SPACE_ARCHIVED,
        RecurringPauseReason.NO_PERMISSION,
    ],
)
async def test_rules_pause_themselves(
    db_session: AsyncSession, reason: RecurringPauseReason
) -> None:
    space, owner, u = await shared_space(db_session, {"Max": Role.MEMBER})
    clock = Clock(START)
    rule = await make_rule(db_session, u["Max"], clock=clock, space_id=space.id)
    spaces = SpaceService(db_session)
    if reason is RecurringPauseReason.LEFT_SPACE:
        await spaces.leave(u["Max"], space.id)
        await db_session.refresh(rule)
        assert not rule.active  # right away, not at the next due date
    elif reason is RecurringPauseReason.SPACE_ARCHIVED:
        await spaces.archive(owner, space.id)
    else:
        await spaces.change_role(owner, space.id, u["Max"].id, Role.VIEWER)

    clock.now = rule.next_run_at
    service = RecurringService(db_session, clock=clock)
    assert await service.run_due() == []
    await db_session.refresh(rule)
    assert (rule.active, rule.paused_reason) == (False, reason)
    expected = (
        SpaceArchivedError
        if reason is RecurringPauseReason.SPACE_ARCHIVED
        else PermissionDeniedError
    )
    with pytest.raises(expected):
        await service.resume(owner, rule.id)


async def test_deleted_space_removes_its_rules(db_session: AsyncSession) -> None:
    space, owner, _u = await shared_space(db_session, {})
    rule_id = (await make_rule(db_session, owner, space_id=space.id)).id
    await SpaceService(db_session).delete(owner, space.id)
    stmt = select(RecurringRule.id).where(RecurringRule.id == rule_id)
    assert await db_session.scalar(stmt) is None


# --------------------------------------------------------------------------- permissions
async def test_who_manages_a_rule(db_session: AsyncSession) -> None:
    space, owner, u = await shared_space(
        db_session, {"Ann": Role.ADMIN, "Max": Role.MEMBER, "Moe": Role.MEMBER, "Vic": Role.VIEWER}
    )
    rule = await make_rule(db_session, u["Max"], space_id=space.id)
    service = RecurringService(db_session)
    for user in (owner, u["Ann"], u["Max"]):
        assert [v.id for v in await service.list_for_user(user)] == [rule.id]
        await service.pause(user, rule.id)
    for user in (u["Moe"], u["Vic"]):
        assert await service.list_for_user(user) == []
        with pytest.raises(PermissionDeniedError):
            await service.delete(user, rule.id)
    stranger = await make_onboarded_user(db_session)
    with pytest.raises(NotFoundError):
        await service.get(stranger, rule.id)

    tx_id = rule.source_transaction_id or 0
    with pytest.raises(PermissionDeniedError):  # a viewer can't add records, so no rules
        await service.create_from_transaction(u["Vic"], tx_id, MONTHLY, 1)
    with pytest.raises(InvalidInputError):
        await service.create_from_transaction(owner, tx_id, WEEKLY, 9)


async def test_same_record_updates_the_rule(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    rule = await make_rule(db_session, user)
    service = RecurringService(db_session, clock=Clock(START))
    again = await service.create_from_transaction(user, rule.source_transaction_id or 0, WEEKLY, 0)
    assert again.id == rule.id
    assert rule.next_run_at == datetime(2027, 2, 1, 4, 0, tzinfo=UTC)
    # The rule is a copy: deleting the record keeps it.
    await TransactionService(db_session).delete(user, rule.source_transaction_id or 0)
    assert len(await service.list_for_user(user)) == 1


# --------------------------------------------------------------------------- bot
async def test_wizard_and_management_screens(db_session: AsyncSession, en_ctx: I18n) -> None:
    user = await make_onboarded_user(db_session, language_code="en")
    message = make_message("/recurring")
    await router.cmd_recurring(message, user, db_session)
    assert "No recurring records yet" in last_text(message.answer)

    tx_id = await save(db_session, user, amount="50000", merchant="Netflix")
    callback = make_callback()
    await router.on_make_recurring(
        callback, TxCallback(action=TxAction.RECURRING, tx_id=tx_id), user, db_session
    )
    assert "How often?" in last_text(callback.message.answer)

    callback = make_callback()
    await router.on_schedule(
        callback, RecurringScheduleCallback(tx_id=tx_id, frequency=MONTHLY), user, db_session
    )
    assert len(buttons(last_markup(callback.message.edit_text))) == 32
    callback = make_callback()
    await router.on_schedule(
        callback, RecurringScheduleCallback(tx_id=tx_id, frequency=WEEKLY), user, db_session
    )
    assert len(buttons(last_markup(callback.message.edit_text))) == 8
    callback = make_callback()
    await router.on_schedule(
        callback,
        RecurringScheduleCallback(tx_id=tx_id, frequency=MONTHLY, day=31),
        user,
        db_session,
    )
    text = last_text(callback.message.edit_text)
    assert "Recurring record created" in text
    assert "day 31 (or the last day" in text

    message = make_message("/recurring")
    await router.cmd_recurring(message, user, db_session)
    assert "Netflix" in last_text(message.answer)
    data = last_markup(message.answer).inline_keyboard[0][0].callback_data or ""
    rule_id = RecurringCallback.unpack(data).rule_id
    for action, label in (
        (RecurringAction.OPEN, "⏸ Pause"),
        (RecurringAction.PAUSE, "▶️ Resume"),
        (RecurringAction.RESUME, "⏸ Pause"),
    ):
        callback = make_callback()
        await router.on_rule(
            callback, RecurringCallback(action=action, rule_id=rule_id), user, db_session
        )
        assert buttons(last_markup(callback.message.edit_text))[0] == label
    callback = make_callback()
    target = RecurringCallback(action=RecurringAction.DELETE, rule_id=rule_id)
    await router.on_delete(callback, target, user, db_session)
    assert "Delete this rule?" in last_text(callback.message.edit_text)
    callback = make_callback()
    await router.on_delete_confirm(callback, target, user, db_session)
    assert "No recurring records yet" in last_text(callback.message.edit_text)
