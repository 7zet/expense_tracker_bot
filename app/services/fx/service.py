"""FX use-cases: rate lookup (Redis → DB → live sources), conversion, scheduled fetch, /kurs.

Lookup of "the rate of C on day D" (D is a CBU/Tashkent calendar day):
1. Redis quote cache (key: C + D);
2. the DB row published exactly on D → final;
3. otherwise ask the sources live (CBU, then Frankfurter) — both answer "the last rate published
   on or before D", which covers weekends and holidays — and store what they return;
4. both sources down → the last known DB rate on or before D, flagged `stale`;
5. nothing at all → :class:`FxRateUnavailableError` (the caller keeps "rate pending").
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.fx import UZS, FxSource, RatePoint, cross_rate, fx_day
from app.domain.money import Money
from app.logging import get_logger
from app.models import FxRate
from app.repositories import FxRateRepository
from app.services.errors import ServiceError
from app.services.fx.cache import FxCache, FxQuote
from app.services.fx.clients import FxSourceError, RateSource

log = get_logger(__name__)

Clock = Callable[[], datetime]
# Used to check whether the previous publication is already stored after a fetch.
_PROBE_CURRENCY: Final = "USD"


def _utcnow() -> datetime:
    return datetime.now(UTC)


class FxRateUnavailableError(ServiceError):
    """No rate is known for the currency (never fetched and the sources are unreachable)."""


class FxFetchError(Exception):
    """Every rate source failed during a scheduled fetch."""


@dataclass(frozen=True, slots=True)
class Conversion:
    """An amount converted into `currency` with the quote that was used."""

    amount_minor: int
    currency: str
    quote: FxQuote


@dataclass(frozen=True, slots=True)
class FetchResult:
    source: FxSource
    rate_date: date
    count: int
    errors: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RateRow:
    """One /kurs line: today's rate to UZS and the previous publication."""

    currency: str
    current: FxQuote | None
    previous: FxQuote | None

    @property
    def change(self) -> Decimal | None:
        if self.current is None or self.previous is None:
            return None
        return self.current.rate - self.previous.rate


def _quote_from_row(row: FxRate, *, stale: bool = False) -> FxQuote:
    return FxQuote(
        currency=row.currency,
        base=UZS,
        rate=Decimal(row.rate_to_uzs),
        rate_date=row.date,
        source=row.source,
        stale=stale,
    )


def _quote_from_point(point: RatePoint) -> FxQuote:
    return FxQuote(
        currency=point.currency,
        base=UZS,
        rate=point.rate_to_uzs,
        rate_date=point.rate_date,
        source=point.source.value,
    )


def same_currency_quote(currency: str, on: date) -> FxQuote:
    return FxQuote(currency, currency, Decimal(1), on, FxSource.SAME_CURRENCY.value)


class FxService:
    def __init__(
        self,
        session: AsyncSession,
        sources: Sequence[RateSource],
        cache: FxCache | None = None,
        *,
        clock: Clock = _utcnow,
    ) -> None:
        self.session = session
        self.rates = FxRateRepository(session)
        self.sources = tuple(sources)
        self.cache = cache
        self.clock = clock

    def today(self) -> date:
        return fx_day(self.clock())

    # ------------------------------------------------------------------ lookup
    async def _fetch_one(self, currency: str, on: date) -> tuple[RatePoint | None, bool]:
        """Ask the sources in order. Returns (point, every source failed)."""
        for source in self.sources:
            try:
                return await source.fetch_one(currency, on), False
            except FxSourceError as exc:
                log.warning(
                    "fx.source_failed", source=source.name, currency=currency, error=str(exc)
                )
        return None, True

    async def rate_to_uzs(self, currency: str, on: date) -> FxQuote:
        currency = currency.strip().upper()
        today = self.today()
        on = min(on, today)
        if currency == UZS:
            return same_currency_quote(UZS, on)
        if self.cache is not None and (cached := await self.cache.get(currency, on)) is not None:
            return cached

        row = await self.rates.find_on_or_before(currency, on)
        quote: FxQuote | None = None
        if row is not None and row.date == on:
            quote = _quote_from_row(row)
        else:
            point, all_failed = await self._fetch_one(currency, on)
            if point is not None:
                await self.rates.upsert_many([point], self.clock())
            if (
                point is not None
                and point.rate_date <= on
                and (row is None or point.rate_date >= row.date)
            ):
                quote = _quote_from_point(point)
            elif row is not None:
                quote = _quote_from_row(row, stale=all_failed)
                if all_failed:
                    log.warning("fx.rate_stale", currency=currency, on=on, rate_date=row.date)
        if quote is None:
            raise FxRateUnavailableError(f"no rate for {currency} on {on}")
        if self.cache is not None:
            await self.cache.set(quote, on, today=today)
        return quote

    async def quote(self, currency: str, base: str, on: date) -> FxQuote:
        """Units of `base` per 1 `currency` on day `on` (cross rates go through UZS)."""
        currency, base = currency.strip().upper(), base.strip().upper()
        if currency == base:
            return same_currency_quote(currency, min(on, self.today()))
        leg_from = await self.rate_to_uzs(currency, on)
        leg_to = await self.rate_to_uzs(base, on)
        legs = [q for q in (leg_from, leg_to) if not q.is_same_currency]
        sources = list(dict.fromkeys(q.source for q in legs))
        return FxQuote(
            currency=currency,
            base=base,
            rate=cross_rate(leg_from.rate, leg_to.rate),
            rate_date=min(q.rate_date for q in legs),
            source="+".join(sources),
            stale=any(q.stale for q in legs),
        )

    async def convert(self, amount_minor: int, currency: str, base: str, on: date) -> Conversion:
        quote = await self.quote(currency, base, on)
        money = Money(amount_minor, currency).convert(quote.rate, base)
        return Conversion(money.amount_minor, money.currency, quote)

    # ------------------------------------------------------------------ scheduled fetch
    async def fetch_and_store(self) -> FetchResult:
        """Fetch the latest rates (primary source first) and upsert them. Raises FxFetchError."""
        errors: list[str] = []
        for source in self.sources:
            try:
                points = await source.fetch_all(None)
            except FxSourceError as exc:
                errors.append(f"{source.name}: {exc}")
                log.warning("fx.fetch_source_failed", source=source.name, error=str(exc))
                continue
            now = self.clock()
            count = await self.rates.upsert_many(points, now)
            latest = max(p.rate_date for p in points)
            await self._ensure_previous(source, latest, now)
            return FetchResult(source.name, latest, count, tuple(errors))
        raise FxFetchError("; ".join(errors) or "no rate sources configured")

    async def _ensure_previous(self, source: RateSource, latest: date, now: datetime) -> None:
        """Store the publication before `latest` too (for /kurs ▲/▼). Best effort."""
        if await self.rates.has_rate_before(_PROBE_CURRENCY, latest):
            return
        try:
            points = await source.fetch_all(latest - timedelta(days=1))
        except FxSourceError as exc:
            log.warning("fx.previous_fetch_failed", source=source.name, error=str(exc))
            return
        await self.rates.upsert_many(points, now)

    # ------------------------------------------------------------------ /kurs
    async def overview(self, currencies: Sequence[str]) -> list[RateRow]:
        today = self.today()
        rows = []
        for currency in currencies:
            try:
                current = await self.rate_to_uzs(currency, today)
            except FxRateUnavailableError:
                rows.append(RateRow(currency, None, None))
                continue
            previous: FxQuote | None
            try:
                previous = await self.rate_to_uzs(currency, current.rate_date - timedelta(days=1))
            except FxRateUnavailableError:
                previous = None
            if previous is not None and previous.rate_date >= current.rate_date:
                previous = None
            rows.append(RateRow(currency, current, previous))
        return rows


@dataclass(frozen=True, slots=True)
class FxContext:
    """Long-lived FX dependencies (HTTP sources + Redis cache) shared by bot and workers."""

    sources: Sequence[RateSource]
    cache: FxCache | None = None

    def service(self, session: AsyncSession, *, clock: Clock = _utcnow) -> FxService:
        return FxService(session, self.sources, self.cache, clock=clock)
