"""FX in the record flow: snapshot on save, stale/pending, backfill, reports, draft previews,
base-currency changes and the scheduled worker task (real Postgres + Redis, fake sources)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock

import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.schemas import ParsedTransaction
from app.domain.enums import Role, Source, SpaceType, TransactionKind
from app.domain.fx import FxSource, RatePoint
from app.domain.money import UnknownCurrencyError
from app.domain.periods import Period
from app.domain.permissions import PermissionDeniedError
from app.models import User
from app.repositories import FxRateRepository
from app.services import ReportService, SpaceService, TransactionService
from app.services.errors import BaseCurrencyLockedError, SpaceArchivedError
from app.services.fx import FetchFailureTracker, FxCache, FxService, RateSource
from app.workers import jobs
from tests.fx_helpers import CBU_POINTS, NOW, TODAY, FakeSource, point
from tests.integration.factories import make_onboarded_user, make_user
from tests.integration.test_drafts_transactions import Clock, add_member

pytestmark = pytest.mark.integration


def fx_service(
    session: AsyncSession, *, up: bool = True, points: list[RatePoint] | None = None
) -> FxService:
    sources: list[RateSource] = [
        FakeSource(FxSource.CBU, CBU_POINTS if points is None else points, fail=not up),
        FakeSource(FxSource.FRANKFURTER, CBU_POINTS if points is None else points, fail=not up),
    ]
    return FxService(session, sources, clock=lambda: NOW)


async def save(
    session: AsyncSession,
    user: User,
    fx: FxService | None,
    *,
    amount: str = "25",
    currency: str = "USD",
    at: datetime = NOW - timedelta(hours=1),
    space_id: int | None = None,
) -> TransactionService:
    service = TransactionService(session, clock=Clock(NOW), fx=fx)
    view = await service.drafts.create(
        user,
        ParsedTransaction(
            kind=TransactionKind.EXPENSE,
            amount=Decimal(amount),
            currency=currency,
            merchant="Shop",
            occurred_at=at,
        ),
        space_id=space_id or user.active_space_id or 0,
        source=Source.TEXT,
    )
    await service.create_from_draft(user, view.id)
    return service


async def last_tx(session: AsyncSession, user: User) -> Any:
    [view] = await TransactionService(session).list_recent(user, user.active_space_id or 0, 1)
    return view


# ----------------------------------------------------------------------------- snapshot
async def test_save_converts_and_snapshots(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    await save(db_session, user, fx_service(db_session))
    view = await last_tx(db_session, user)
    t = view.transaction
    assert (t.amount_minor, t.currency) == (2500, "USD")
    assert t.base_amount_minor == 30369275  # 25 × 12 147.71 = 303 692.75 so'm
    assert (t.fx_rate, t.fx_date, t.fx_source, t.fx_stale) == (
        Decimal("12147.71"),
        TODAY,
        "cbu",
        False,
    )
    conversion = view.conversion
    assert conversion is not None
    assert (conversion.amount_minor, conversion.currency) == (30369275, "UZS")
    assert not view.rate_pending


async def test_same_currency_uses_cbu_day(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    # 20:00 UTC on 10 Dec is already 11 Dec in Tashkent.
    await save(
        db_session,
        user,
        None,
        amount="45000",
        currency="UZS",
        at=datetime(2026, 12, 10, 20, 0, tzinfo=NOW.tzinfo),
    )
    t = (await last_tx(db_session, user)).transaction
    assert (t.base_amount_minor, t.fx_rate, t.fx_date, t.fx_source) == (
        4_500_000,
        Decimal(1),
        TODAY,
        "same_currency",
    )
    assert (await last_tx(db_session, user)).conversion is None


async def test_weekend_record_uses_saturday_rate(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    sunday_noon = datetime(2026, 12, 6, 7, 0, tzinfo=NOW.tzinfo)
    await save(db_session, user, fx_service(db_session), at=sunday_noon)
    t = (await last_tx(db_session, user)).transaction
    assert (t.fx_date, t.fx_rate) == (date(2026, 12, 5), Decimal("12084.47"))


async def test_sources_down_with_known_rate_is_stale(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    await FxRateRepository(db_session).upsert_many(
        [point("USD", date(2026, 12, 10), "12121.40")], NOW
    )
    await save(db_session, user, fx_service(db_session, up=False))
    view = await last_tx(db_session, user)
    assert view.transaction.fx_stale
    assert view.transaction.base_amount_minor == 30303500  # 25 × 12 121.40
    assert view.conversion is not None
    assert view.conversion.quote.stale


async def test_no_rate_at_all_stays_pending(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    await save(db_session, user, fx_service(db_session, up=False))
    view = await last_tx(db_session, user)
    assert view.rate_pending
    assert view.conversion is None
    assert view.transaction.fx_source is None


async def test_cross_currency_space(db_session: AsyncSession) -> None:
    owner = await make_onboarded_user(db_session)
    trip = await SpaceService(db_session).create(
        owner, name="Trip", space_type=SpaceType.TRIP, base_currency="EUR"
    )
    await save(
        db_session, owner, fx_service(db_session), amount="100000", currency="UZS", space_id=trip.id
    )
    [view] = await TransactionService(db_session).list_recent(owner, trip.id, 1)
    t = view.transaction
    # 100 000 so'm / 13 193.63 = 7.5794... EUR
    assert t.fx_rate == Decimal("0.0000757942")
    assert (t.base_amount_minor, t.fx_source) == (758, "cbu")


async def test_edit_amount_and_date_resnapshot(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    fx = fx_service(db_session)
    service = await save(db_session, user, fx)
    tx_id = (await last_tx(db_session, user)).id
    edited = await service.set_amount(user, tx_id, "10$")
    assert edited.transaction.base_amount_minor == 12147710
    edited = await service.set_date(user, tx_id, "05.12.2026")
    assert edited.transaction.fx_date == date(2026, 12, 5)
    assert edited.transaction.base_amount_minor == 12084470


# ----------------------------------------------------------------------------- drafts
async def test_draft_preview_conversion(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    service = TransactionService(db_session, clock=Clock(NOW), fx=fx_service(db_session))
    view = await service.drafts.create(
        user,
        ParsedTransaction(
            kind=TransactionKind.EXPENSE, amount=Decimal("3"), currency="USD", occurred_at=NOW
        ),
        space_id=user.active_space_id or 0,
        source=Source.TEXT,
    )
    assert view.conversion is not None
    assert view.conversion.amount_minor == 3644313  # 36 443.13 so'm
    again = await service.drafts.get_view(user, view.id)
    assert again.conversion == view.conversion

    # Sources down: today's rate was stored by the first lookup, so the DB layer answers.
    offline = TransactionService(db_session, clock=Clock(NOW), fx=fx_service(db_session, up=False))
    assert (await offline.drafts.get_view(user, view.id)).conversion == view.conversion
    # No FX service at all (or no rate ever): no preview, the card says "rate pending".
    assert (await TransactionService(db_session).drafts.get_view(user, view.id)).conversion is None


# ----------------------------------------------------------------------------- backfill
async def test_backfill_fills_pending_and_refreshes_stale(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    await save(db_session, user, None)  # Phase 2 style: rate pending
    await FxRateRepository(db_session).upsert_many(
        [point("USD", date(2026, 12, 10), "12121.40")], NOW
    )
    await save(db_session, user, fx_service(db_session, up=False), amount="10")  # stale

    report = await ReportService(db_session, clock=Clock(NOW)).build(user, Period.TODAY)
    assert report.pending_fx == 1
    assert report.expense_minor == 12121400

    # Sources still down: nothing better than what is stored.
    down = TransactionService(db_session, fx=fx_service(db_session, up=False))
    result = await down.backfill_fx()
    assert (result.filled, result.refreshed, result.remaining) == (1, 0, 2)  # filled but stale

    up = TransactionService(db_session, fx=fx_service(db_session))
    result = await up.backfill_fx()
    assert (result.filled, result.refreshed, result.remaining) == (0, 2, 0)
    for view in await TransactionService(db_session).list_recent(user, user.active_space_id or 0):
        assert view.transaction.fx_rate == Decimal("12147.71")
        assert not view.transaction.fx_stale

    report = await ReportService(db_session, clock=Clock(NOW)).build(user, Period.TODAY)
    assert report.pending_fx == 0
    assert report.expense_minor == 30369275 + 12147710

    assert await up.backfill_fx() == type(result)(0, 0, 0)  # idempotent


async def test_backfill_skips_deleted_and_unknown(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    service = await save(db_session, user, None)
    await service.delete(user, (await last_tx(db_session, user)).id)
    await save(db_session, user, None, currency="CHF")
    result = await TransactionService(db_session, fx=fx_service(db_session)).backfill_fx()
    assert (result.filled, result.refreshed, result.remaining) == (0, 0, 1)


# ----------------------------------------------------------------------------- base currency
async def test_change_base_currency_rules(db_session: AsyncSession) -> None:
    owner = await make_onboarded_user(db_session)
    spaces = SpaceService(db_session)
    team = await spaces.create(owner, name="Uy", space_type=SpaceType.TEAM)
    admin, member = await make_user(db_session), await make_user(db_session)
    await add_member(db_session, team.id, admin, Role.ADMIN)
    await add_member(db_session, team.id, member, Role.MEMBER)

    assert (await spaces.set_base_currency(owner, team.id, "usd")).base_currency == "USD"
    assert (await spaces.set_base_currency(admin, team.id, "EUR")).base_currency == "EUR"
    with pytest.raises(PermissionDeniedError):
        await spaces.set_base_currency(member, team.id, "UZS")
    with pytest.raises(UnknownCurrencyError):
        await spaces.set_base_currency(owner, team.id, "XYZ")

    # Personal space: the owner may change it while it is empty.
    personal = owner.active_space_id or 0
    assert (await spaces.set_base_currency(owner, personal, "USD")).base_currency == "USD"
    await spaces.set_base_currency(owner, personal, "UZS")

    # A live record locks the currency; a deleted one does not.
    service = await save(db_session, owner, None, currency="UZS", amount="1000", space_id=team.id)
    with pytest.raises(BaseCurrencyLockedError) as exc:
        await spaces.check_base_currency_change(owner, team.id)
    assert exc.value.records == 1
    [view] = await TransactionService(db_session).list_recent(owner, team.id, 1)
    await service.delete(owner, view.id)
    assert (await spaces.set_base_currency(owner, team.id, "UZS")).base_currency == "UZS"

    await spaces.archive(owner, team.id)
    with pytest.raises(SpaceArchivedError):
        await spaces.set_base_currency(owner, team.id, "USD")


# ----------------------------------------------------------------------------- worker
class _Ctx:
    """FxContext stand-in whose services run at the fixed test clock."""

    def __init__(self, sources: list[RateSource], cache: FxCache) -> None:
        self.sources = sources
        self.cache = cache

    def service(self, session: AsyncSession) -> FxService:
        return FxService(session, self.sources, self.cache, clock=lambda: NOW)


def worker_ctx(session: AsyncSession, redis: Redis, *, up: bool) -> dict[str, Any]:
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session  # the test session; never closed by the task

    sources: list[RateSource] = [
        FakeSource(FxSource.CBU, CBU_POINTS, fail=not up),
        FakeSource(FxSource.FRANKFURTER, CBU_POINTS, fail=not up),
    ]
    bot = AsyncMock()
    return {
        "session_factory": factory,
        "fx": _Ctx(sources, FxCache(redis)),
        "fx_failures": FetchFailureTracker(redis, threshold=2),
        "bot": bot,
        "admin_tg_id": 777,
    }


async def test_fetch_job_stores_rates_backfills_and_alerts(
    db_session: AsyncSession, redis: Redis
) -> None:
    user = await make_onboarded_user(db_session)
    await save(db_session, user, None)  # rate pending
    await db_session.commit()  # a failed run rolls back only its own work

    down = worker_ctx(db_session, redis, up=False)
    assert await jobs.fetch_fx_rates(down) == {"ok": False, "failures": 1}
    down["bot"].send_message.assert_not_awaited()
    assert (await jobs.fetch_fx_rates(down))["failures"] == 2
    down["bot"].send_message.assert_awaited_once()  # threshold reached → one alert
    assert down["bot"].send_message.await_args.args[0] == 777
    await jobs.fetch_fx_rates(down)
    down["bot"].send_message.assert_awaited_once()  # no spam

    up = worker_ctx(db_session, redis, up=True)
    result = await jobs.fetch_fx_rates(up)
    assert result == {
        "ok": True,
        "source": "cbu",
        "rate_date": TODAY.isoformat(),
        "count": 3,
        "filled": 1,
        "refreshed": 0,
        "remaining": 0,
    }
    up["bot"].send_message.assert_awaited_once()  # "recovered"
    assert "again" in up["bot"].send_message.await_args.args[1]
    assert not (await last_tx(db_session, user)).rate_pending

    await jobs.fetch_fx_rates(up)
    assert up["bot"].send_message.await_count == 1


async def test_notify_admin_without_bot() -> None:
    assert await jobs.notify_admin({"bot": None, "admin_tg_id": None}, "hi") is False


async def test_notify_admin_telegram_error() -> None:
    from aiogram.exceptions import TelegramBadRequest
    from aiogram.methods import SendMessage

    bot = AsyncMock()
    bot.send_message.side_effect = TelegramBadRequest(
        method=SendMessage(chat_id=1, text="x"), message="chat not found"
    )
    assert await jobs.notify_admin({"bot": bot, "admin_tg_id": 1}, "hi") is False
