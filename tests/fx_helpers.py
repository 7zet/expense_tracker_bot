"""Shared FX test helpers: recorded responses (tests/fixtures/fx/) and fake rate sources."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

from app.domain.fx import FxSource, RatePoint
from app.services.fx import FxSourceError

FIXTURES = Path(__file__).parent / "fixtures" / "fx"
CBU_URL = "https://cbu.uz/uz/arkhiv-kursov-valyut/json/"
FRANKFURTER_URL = "https://api.frankfurter.dev/v2/providers/cbu/rates"
# 2026-12-11 15:00 in Tashkent — "today" of the recorded CBU fixtures.
NOW = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
TODAY = date(2026, 12, 11)


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def frankfurter_pairs() -> dict[str, bytes]:
    """base currency → recorded `?base=X&quotes=UZS&date=2026-12-10` response body."""
    result = {}
    for line in (FIXTURES / "frankfurter_pairs_2026-12-10.jsonl").read_text().splitlines():
        rows = json.loads(line)
        result[rows[0]["base"]] = line.encode()
    return result


def mock_http(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def json_response(body: bytes | str, status: int = 200) -> httpx.Response:
    content = body.encode() if isinstance(body, str) else body
    return httpx.Response(status, content=content, headers={"Content-Type": "application/json"})


def point(currency: str, day: date, rate: str, source: FxSource = FxSource.CBU) -> RatePoint:
    return RatePoint(currency, day, Decimal(rate), source)


class FakeSource:
    """In-memory rate source with "last published on or before" semantics, like the real ones."""

    def __init__(self, name: FxSource, points: list[RatePoint], *, fail: bool = False) -> None:
        self.name = name
        self.points = [p if p.source is name else _with_source(p, name) for p in points]
        self.fail = fail
        self.calls: list[tuple[str, Any]] = []

    def _check(self) -> None:
        if self.fail:
            raise FxSourceError(f"{self.name} is down")

    async def fetch_one(self, currency: str, on: date) -> RatePoint | None:
        self.calls.append(("one", (currency, on)))
        self._check()
        found = [p for p in self.points if p.currency == currency and p.rate_date <= on]
        return max(found, key=lambda p: p.rate_date) if found else None

    async def fetch_all(self, on: date | None = None) -> list[RatePoint]:
        self.calls.append(("all", on))
        self._check()
        days = sorted({p.rate_date for p in self.points if on is None or p.rate_date <= on})
        if not days:
            raise FxSourceError("nothing published")
        return [p for p in self.points if p.rate_date == days[-1]]


def _with_source(p: RatePoint, source: FxSource) -> RatePoint:
    return RatePoint(p.currency, p.rate_date, p.rate_to_uzs, source)


# Real CBU values (tests/fixtures/fx): Sat 05.12 (also valid Sun 06, Mon 07), Thu 10.12, Fri 11.12.
CBU_POINTS = [
    point("USD", date(2026, 12, 5), "12084.47"),
    point("EUR", date(2026, 12, 5), "13059.69"),
    point("USD", date(2026, 12, 10), "12121.40"),
    point("EUR", date(2026, 12, 10), "13177.17"),
    point("RUB", date(2026, 12, 10), "146.96"),
    point("USD", date(2026, 12, 11), "12147.71"),
    point("EUR", date(2026, 12, 11), "13193.63"),
    point("RUB", date(2026, 12, 11), "147.47"),
]
