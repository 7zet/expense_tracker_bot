"""FxService against real Postgres + Redis with fake rate sources: cache layers, weekends,
fallback order, stale rates, cross rates, scheduled fetch, /kurs overview."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.fx import FxSource, RatePoint
from app.models import FxRate
from app.repositories import FxRateRepository
from app.services.fx import (
    FetchFailureTracker,
    FxCache,
    FxFetchError,
    FxQuote,
    FxRateUnavailableError,
    FxService,
)
from app.services.fx.cache import FINAL_TTL_SEC, PROVISIONAL_TTL_SEC, STALE_TTL_SEC
from tests.fx_helpers import CBU_POINTS, NOW, TODAY, FakeSource, point

pytestmark = pytest.mark.integration


def make_service(
    session: AsyncSession,
    redis: Redis | None = None,
    *,
    cbu_fail: bool = False,
    fr_fail: bool = False,
    cbu_points: list[RatePoint] | None = None,
    fr_points: list[RatePoint] | None = None,
) -> tuple[FxService, FakeSource, FakeSource]:
    cbu = FakeSource(FxSource.CBU, CBU_POINTS if cbu_points is None else cbu_points, fail=cbu_fail)
    fr = FakeSource(
        FxSource.FRANKFURTER, CBU_POINTS if fr_points is None else fr_points, fail=fr_fail
    )
    cache = FxCache(redis) if redis is not None else None
    return FxService(session, [cbu, fr], cache, clock=lambda: NOW), cbu, fr


async def store(session: AsyncSession, *points: object) -> None:
    await FxRateRepository(session).upsert_many(points, NOW)  # type: ignore[arg-type]


# ----------------------------------------------------------------------------- lookup
async def test_uzs_is_always_one(db_session: AsyncSession) -> None:
    service, cbu, _fr = make_service(db_session)
    quote = await service.rate_to_uzs("uzs", TODAY)
    assert quote.rate == Decimal(1)
    assert quote.is_same_currency
    assert cbu.calls == []


async def test_exact_db_row_needs_no_network(db_session: AsyncSession) -> None:
    await store(db_session, point("USD", TODAY, "12147.71"))
    service, cbu, fr = make_service(db_session)
    quote = await service.rate_to_uzs("USD", TODAY)
    assert (quote.rate, quote.rate_date, quote.source, quote.stale) == (
        Decimal("12147.71"),
        TODAY,
        "cbu",
        False,
    )
    assert cbu.calls == fr.calls == []


async def test_weekend_uses_last_published_rate_and_caches(
    db_session: AsyncSession, redis: Redis
) -> None:
    service, cbu, _fr = make_service(db_session, redis)
    sunday = date(2026, 12, 6)
    quote = await service.rate_to_uzs("USD", sunday)
    assert (quote.rate_date, quote.rate, quote.stale) == (
        date(2026, 12, 5),
        Decimal("12084.47"),
        False,
    )
    # Stored in the DB under its real publication date...
    row = await FxRateRepository(db_session).find_on_or_before("USD", sunday)
    assert row is not None
    assert row.date == date(2026, 12, 5)
    # ...and cached in Redis for the asked day: the second lookup never reaches a source.
    again = await service.rate_to_uzs("USD", sunday)
    assert again == quote
    assert cbu.calls == [("one", ("USD", sunday))]
    assert await redis.ttl(FxCache.key("USD", sunday)) > PROVISIONAL_TTL_SEC  # past day: final


async def test_cache_layer_is_used_first(db_session: AsyncSession, redis: Redis) -> None:
    cached = FxQuote("USD", "UZS", Decimal("1"), TODAY, "cbu")
    await FxCache(redis).set(cached, TODAY, today=TODAY)
    service, cbu, _fr = make_service(db_session, redis)
    assert await service.rate_to_uzs("USD", TODAY) == cached
    assert cbu.calls == []


async def test_corrupt_cache_entry_is_ignored(db_session: AsyncSession, redis: Redis) -> None:
    await redis.set(FxCache.key("USD", TODAY), "{broken")
    service, _cbu, _fr = make_service(db_session, redis)
    assert (await service.rate_to_uzs("USD", TODAY)).rate == Decimal("12147.71")


async def test_future_date_is_clamped_to_today(db_session: AsyncSession) -> None:
    service, cbu, _fr = make_service(db_session)
    quote = await service.rate_to_uzs("USD", TODAY + timedelta(days=30))
    assert quote.rate_date == TODAY
    assert cbu.calls == [("one", ("USD", TODAY))]


async def test_fallback_to_frankfurter_when_cbu_is_down(db_session: AsyncSession) -> None:
    service, cbu, fr = make_service(db_session, cbu_fail=True)
    quote = await service.rate_to_uzs("USD", TODAY)
    assert quote.source == "frankfurter"
    assert quote.rate == Decimal("12147.71")
    assert not quote.stale
    assert len(cbu.calls) == len(fr.calls) == 1


async def test_cbu_preferred_over_frankfurter_for_the_same_day(db_session: AsyncSession) -> None:
    await store(
        db_session,
        point("USD", TODAY, "12147.00", FxSource.FRANKFURTER),
        point("USD", TODAY, "12147.71", FxSource.CBU),
    )
    service, _cbu, _fr = make_service(db_session)
    assert (await service.rate_to_uzs("USD", TODAY)).source == "cbu"


async def test_both_sources_down_uses_last_known_rate_marked_stale(
    db_session: AsyncSession, redis: Redis
) -> None:
    await store(db_session, point("USD", date(2026, 12, 10), "12121.40"))
    service, _cbu, _fr = make_service(db_session, redis, cbu_fail=True, fr_fail=True)
    quote = await service.rate_to_uzs("USD", TODAY)
    assert quote.stale
    assert (quote.rate, quote.rate_date) == (Decimal("12121.40"), date(2026, 12, 10))
    assert 0 < await redis.ttl(FxCache.key("USD", TODAY)) <= STALE_TTL_SEC


async def test_no_rate_anywhere(db_session: AsyncSession) -> None:
    service, _cbu, _fr = make_service(db_session, cbu_fail=True, fr_fail=True)
    with pytest.raises(FxRateUnavailableError):
        await service.rate_to_uzs("USD", TODAY)
    service, _cbu, _fr = make_service(db_session)  # sources up, currency unknown to them
    with pytest.raises(FxRateUnavailableError):
        await service.rate_to_uzs("CHF", TODAY)


async def test_older_db_row_beats_a_lagging_source(db_session: AsyncSession) -> None:
    await store(db_session, point("USD", date(2026, 12, 10), "12121.40"))
    lagging = [point("USD", date(2026, 12, 5), "12084.47")]
    service, _cbu, _fr = make_service(db_session, cbu_points=lagging)
    quote = await service.rate_to_uzs("USD", TODAY)
    assert quote.rate_date == date(2026, 12, 10)
    assert not quote.stale


async def test_cache_ttls(redis: Redis) -> None:
    cache = FxCache(redis)
    yesterday = TODAY - timedelta(days=1)
    await cache.set(FxQuote("USD", "UZS", Decimal(1), TODAY, "cbu"), TODAY, today=TODAY)
    await cache.set(FxQuote("EUR", "UZS", Decimal(1), yesterday, "cbu"), TODAY, today=TODAY)
    await cache.set(FxQuote("RUB", "UZS", Decimal(1), yesterday, "cbu", True), TODAY, today=TODAY)
    assert FINAL_TTL_SEC - 5 < await redis.ttl(FxCache.key("USD", TODAY)) <= FINAL_TTL_SEC
    assert 0 < await redis.ttl(FxCache.key("EUR", TODAY)) <= PROVISIONAL_TTL_SEC
    assert 0 < await redis.ttl(FxCache.key("RUB", TODAY)) <= STALE_TTL_SEC
    restored = await cache.get("RUB", TODAY)
    assert restored is not None
    assert restored.stale


# ----------------------------------------------------------------------------- cross rates
async def test_cross_rate_via_uzs(db_session: AsyncSession) -> None:
    service, _cbu, _fr = make_service(db_session)
    quote = await service.quote("USD", "EUR", TODAY)
    assert quote.rate == Decimal("0.9207253804")
    assert (quote.base, quote.rate_date, quote.source) == ("EUR", TODAY, "cbu")

    to_usd = await service.quote("UZS", "USD", TODAY)
    assert to_usd.rate == Decimal("0.0000823200")
    conversion = await service.convert(10_000_000, "UZS", "USD", TODAY)  # 100 000 so'm
    assert conversion.amount_minor == 823  # 8.23 USD
    assert (await service.quote("usd", "USD", TODAY)).is_same_currency


async def test_cross_rate_mixed_sources_and_stale(db_session: AsyncSession) -> None:
    await store(
        db_session,
        point("USD", TODAY, "12147.71", FxSource.CBU),
        point("EUR", date(2026, 12, 10), "13177.17", FxSource.FRANKFURTER),
    )
    service, _cbu, _fr = make_service(db_session, cbu_fail=True, fr_fail=True)
    quote = await service.quote("USD", "EUR", TODAY)
    assert quote.source == "cbu+frankfurter"
    assert quote.rate_date == date(2026, 12, 10)
    assert quote.stale


async def test_convert_usd_to_uzs(db_session: AsyncSession) -> None:
    service, _cbu, _fr = make_service(db_session)
    conversion = await service.convert(2500, "USD", "UZS", TODAY)  # 25 USD
    assert (conversion.amount_minor, conversion.currency) == (30369275, "UZS")
    assert conversion.quote.rate == Decimal("12147.71")


# ----------------------------------------------------------------------------- fetch
async def count_rates(session: AsyncSession) -> int:
    return int((await session.execute(select(func.count()).select_from(FxRate))).scalar_one())


async def test_fetch_and_store_is_idempotent_and_keeps_previous_day(
    db_session: AsyncSession,
) -> None:
    service, cbu, _fr = make_service(db_session)
    result = await service.fetch_and_store()
    assert (result.source, result.rate_date, result.count) == (FxSource.CBU, TODAY, 3)
    # The publication before the latest is fetched once, for /kurs ▲/▼.
    assert cbu.calls == [("all", None), ("all", TODAY - timedelta(days=1))]
    assert await count_rates(db_session) == 6

    await service.fetch_and_store()
    assert await count_rates(db_session) == 6  # upsert: no duplicates
    assert cbu.calls[-1] == ("all", None)  # previous day already stored


async def test_fetch_falls_back_and_fails(db_session: AsyncSession) -> None:
    service, _cbu, _fr = make_service(db_session, cbu_fail=True)
    result = await service.fetch_and_store()
    assert result.source is FxSource.FRANKFURTER
    assert result.errors
    assert "cbu" in result.errors[0]

    service, _cbu, _fr = make_service(db_session, cbu_fail=True, fr_fail=True)
    with pytest.raises(FxFetchError, match="frankfurter"):
        await service.fetch_and_store()


async def test_fetch_previous_day_failure_is_not_fatal(db_session: AsyncSession) -> None:
    only_today = [p for p in CBU_POINTS if p.rate_date == TODAY]
    service, _cbu, _fr = make_service(db_session, cbu_points=only_today)
    result = await service.fetch_and_store()
    assert result.count == 3


async def test_upsert_refreshes_rate(db_session: AsyncSession) -> None:
    await store(db_session, point("USD", TODAY, "1.00"))
    await store(db_session, point("USD", TODAY, "2.00"))
    row = await FxRateRepository(db_session).find_on_or_before("USD", TODAY)
    await db_session.refresh(row)
    assert row is not None
    assert row.rate_to_uzs == Decimal("2.00")
    assert await FxRateRepository(db_session).upsert_many([], NOW) == 0


# ----------------------------------------------------------------------------- /kurs
async def test_overview_with_change(db_session: AsyncSession) -> None:
    service, _cbu, _fr = make_service(db_session)
    await service.fetch_and_store()
    rows = {r.currency: r for r in await service.overview(["USD", "RUB", "CHF"])}
    assert rows["USD"].current is not None
    assert rows["USD"].previous is not None
    assert rows["USD"].previous.rate_date == date(2026, 12, 10)
    assert rows["USD"].change == Decimal("26.31")  # same as CBU's own "Diff"
    assert rows["RUB"].change == Decimal("0.51")
    assert rows["CHF"].current is None
    assert rows["CHF"].change is None


async def test_overview_without_previous_publication(db_session: AsyncSession) -> None:
    service, _cbu, _fr = make_service(
        db_session, cbu_points=[point("USD", TODAY, "12147.71")], fr_points=[]
    )
    [row] = await service.overview(["USD"])
    assert row.current is not None
    assert row.previous is None
    assert row.change is None


# ----------------------------------------------------------------------------- alerts
async def test_failure_tracker_alerts_once_and_recovers(redis: Redis) -> None:
    tracker = FetchFailureTracker(redis, threshold=3)
    assert await tracker.record_success() is False  # nothing to recover from
    assert await tracker.record_failure() == (1, False)
    assert await tracker.record_failure() == (2, False)
    assert await tracker.record_failure() == (3, True)  # alert now
    assert await tracker.record_failure() == (4, False)  # ...but only once per outage
    assert await tracker.record_success() is True  # → "recovered" note
    assert await tracker.record_failure() == (1, False)  # counter reset
