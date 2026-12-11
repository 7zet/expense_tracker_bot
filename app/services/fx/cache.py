"""Redis layers of the FX service: the quote cache and the failure counter for admin alerts."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Final

from redis.asyncio import Redis

from app.config import APP_SLUG
from app.domain.fx import FxSource

PREFIX: Final = f"{APP_SLUG}:fx"
# A quote whose rate date equals the asked day (or any quote for a past day) never changes.
FINAL_TTL_SEC: Final = 7 * 24 * 3600
# "Today" answered by an older publication: a newer one may still appear today.
PROVISIONAL_TTL_SEC: Final = 30 * 60
# Last-known rate used while both sources are down: retry the sources soon.
STALE_TTL_SEC: Final = 5 * 60


@dataclass(frozen=True, slots=True)
class FxQuote:
    """`rate` units of `base` for 1 unit of `currency`, valid from `rate_date`."""

    currency: str
    base: str
    rate: Decimal
    rate_date: date
    source: str
    stale: bool = False

    def to_json(self) -> str:
        return json.dumps(
            {
                "currency": self.currency,
                "base": self.base,
                "rate": str(self.rate),
                "rate_date": self.rate_date.isoformat(),
                "source": self.source,
                "stale": self.stale,
            }
        )

    @classmethod
    def from_json(cls, raw: str | bytes) -> FxQuote:
        data = json.loads(raw)
        return cls(
            currency=data["currency"],
            base=data["base"],
            rate=Decimal(data["rate"]),
            rate_date=date.fromisoformat(data["rate_date"]),
            source=data["source"],
            stale=bool(data["stale"]),
        )

    @property
    def is_same_currency(self) -> bool:
        return self.source == FxSource.SAME_CURRENCY


class FxCache:
    """Quotes to UZS keyed by (currency, asked day)."""

    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    @staticmethod
    def key(currency: str, on: date) -> str:
        return f"{PREFIX}:rate:{currency}:{on.isoformat()}"

    async def get(self, currency: str, on: date) -> FxQuote | None:
        raw = await self.redis.get(self.key(currency, on))
        if raw is None:
            return None
        try:
            return FxQuote.from_json(raw)
        except (ValueError, KeyError):
            return None

    async def set(self, quote: FxQuote, on: date, *, today: date) -> None:
        if quote.stale:
            ttl = STALE_TTL_SEC
        elif quote.rate_date == on or on < today:
            ttl = FINAL_TTL_SEC
        else:
            ttl = PROVISIONAL_TTL_SEC
        await self.redis.set(self.key(quote.currency, on), quote.to_json(), ex=ttl)


class FetchFailureTracker:
    """Counts consecutive failed scheduled fetches; tells when to alert (once) and recover."""

    COUNTER: Final = f"{PREFIX}:fetch_failures"
    ALERTED: Final = f"{PREFIX}:fetch_alerted"

    def __init__(self, redis: Redis, threshold: int) -> None:
        self.redis = redis
        self.threshold = threshold

    async def record_failure(self) -> tuple[int, bool]:
        """Returns (consecutive failures, alert now?). Alerts once per outage."""
        failures = int(await self.redis.incr(self.COUNTER))
        alert = False
        if failures >= self.threshold:
            alert = bool(await self.redis.set(self.ALERTED, "1", nx=True))
        return failures, alert

    async def record_success(self) -> bool:
        """Reset the counter. True if an alert had been sent (→ send a "recovered" note)."""
        await self.redis.delete(self.COUNTER)
        return bool(await self.redis.delete(self.ALERTED))
