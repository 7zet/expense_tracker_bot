from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime

from sqlalchemy import case, select
from sqlalchemy.dialects.postgresql import insert

from app.domain.fx import FxSource, RatePoint
from app.models import FxRate
from app.repositories.base import Repository

# When both sources published a rate for the same day, the official one wins.
_SOURCE_ORDER = case((FxRate.source == FxSource.CBU.value, 0), else_=1)


class FxRateRepository(Repository):
    async def upsert_many(self, points: Iterable[RatePoint], fetched_at: datetime) -> int:
        """Insert or refresh rates (idempotent: one row per date + currency + source)."""
        rows = [
            {
                "date": p.rate_date,
                "currency": p.currency,
                "source": p.source.value,
                "rate_to_uzs": p.rate_to_uzs,
                "fetched_at": fetched_at,
            }
            for p in points
        ]
        if not rows:
            return 0
        stmt = insert(FxRate).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=[FxRate.date, FxRate.currency, FxRate.source],
            set_={"rate_to_uzs": stmt.excluded.rate_to_uzs, "fetched_at": stmt.excluded.fetched_at},
        )
        await self.session.execute(stmt)
        return len(rows)

    async def find_on_or_before(self, currency: str, on: date) -> FxRate | None:
        """The last rate published on or before `on` (weekends/holidays → previous rate)."""
        stmt = (
            select(FxRate)
            .where(FxRate.currency == currency, FxRate.date <= on)
            .order_by(FxRate.date.desc(), _SOURCE_ORDER)
            .limit(1)
        )
        return (await self.session.scalars(stmt)).first()

    async def has_rate_before(self, currency: str, on: date) -> bool:
        stmt = select(FxRate.date).where(FxRate.currency == currency, FxRate.date < on).limit(1)
        return (await self.session.scalars(stmt)).first() is not None
