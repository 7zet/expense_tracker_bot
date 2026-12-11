"""HTTP clients of the two rate sources (CLAUDE.md §2.5).

Both return :class:`RatePoint` values in UZS per 1 unit and raise :class:`FxSourceError` on
any network/HTTP/format problem, so the service can fall back to the next source.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any, Final, Protocol

import httpx
from pydantic import ValidationError

from app.domain.fx import UZS, FxSource, RatePoint, quantize_rate
from app.domain.money import SUPPORTED_CURRENCIES
from app.logging import get_logger
from app.services.fx.schemas import CbuRate, FrankfurterRate

log = get_logger(__name__)

USER_AGENT: Final = "expense-tracker-ai/fx (+https://github.com/7zet/expense_tracker_bot)"
# The fallback has no "all currencies against UZS" call, so it fetches these one by one.
FALLBACK_CURRENCIES: Final = tuple(sorted(SUPPORTED_CURRENCIES - {UZS}))
_FALLBACK_CONCURRENCY: Final = 4


class FxSourceError(Exception):
    """A rate source could not be used (network, HTTP status, unexpected payload)."""


class RateSource(Protocol):
    name: FxSource

    async def fetch_all(self, on: date | None = None) -> list[RatePoint]:
        """Every rate published on `on` (or the latest when None). Never empty."""
        ...

    async def fetch_one(self, currency: str, on: date) -> RatePoint | None:
        """The rate valid on `on` (last one published on or before). None = unknown currency."""
        ...


def create_http_client(timeout: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(timeout),
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        follow_redirects=True,
    )


async def _get_json(
    http: httpx.AsyncClient, url: str, params: dict[str, str] | None = None
) -> httpx.Response:
    try:
        response = await http.get(url, params=params)
    except httpx.HTTPError as exc:
        raise FxSourceError(f"{url}: {exc.__class__.__name__}: {exc}") from exc
    return response


def _decode(response: httpx.Response) -> Any:
    try:
        return response.json(parse_float=Decimal)
    except ValueError as exc:
        raise FxSourceError(f"{response.url}: invalid JSON") from exc


class CbuClient:
    """Central Bank of Uzbekistan — the source of truth."""

    name = FxSource.CBU

    def __init__(self, http: httpx.AsyncClient, base_url: str) -> None:
        self.http = http
        self.base_url = base_url.rstrip("/") + "/"

    async def _rates(self, path: str) -> list[CbuRate]:
        url = self.base_url + path
        response = await _get_json(self.http, url)
        if response.status_code != httpx.codes.OK:
            raise FxSourceError(f"{url}: HTTP {response.status_code}")
        data = _decode(response)
        if not isinstance(data, list):
            raise FxSourceError(f"{url}: expected a JSON list")
        rates = []
        for item in data:
            try:
                rates.append(CbuRate.model_validate(item))
            except ValidationError as exc:  # skip one odd row, keep the rest
                log.warning("fx.cbu_row_invalid", url=url, error=str(exc), row=str(item)[:200])
        if data and not rates:
            raise FxSourceError(f"{url}: no valid rows")
        return rates

    async def fetch_all(self, on: date | None = None) -> list[RatePoint]:
        rates = await self._rates("" if on is None else f"all/{on.isoformat()}/")
        if not rates:
            raise FxSourceError("cbu: empty rate list")
        return [r.to_point() for r in rates]

    async def fetch_one(self, currency: str, on: date) -> RatePoint | None:
        rates = await self._rates(f"{currency}/{on.isoformat()}/")
        for rate in rates:
            if rate.ccy.upper() == currency:
                return rate.to_point()
        return None  # CBU answers `[]` for a currency it does not publish


class FrankfurterClient:
    """Frankfurter's mirror of the CBU rates — the fallback."""

    name = FxSource.FRANKFURTER

    def __init__(
        self,
        http: httpx.AsyncClient,
        url: str,
        currencies: Sequence[str] = FALLBACK_CURRENCIES,
    ) -> None:
        self.http = http
        self.url = url
        self.currencies = tuple(currencies)

    async def _fetch(self, currency: str, on: date | None) -> RatePoint | None:
        params = {"base": currency, "quotes": UZS}
        if on is not None:
            params["date"] = on.isoformat()
        response = await _get_json(self.http, self.url, params)
        if response.status_code == httpx.codes.UNPROCESSABLE_ENTITY:
            return None  # {"status": 422, "message": "invalid currency: XYZ"}
        if response.status_code != httpx.codes.OK:
            raise FxSourceError(f"frankfurter {currency}: HTTP {response.status_code}")
        data = _decode(response)
        if not isinstance(data, list):
            raise FxSourceError(f"frankfurter {currency}: expected a JSON list")
        try:
            rows = [FrankfurterRate.model_validate(item) for item in data]
        except ValidationError as exc:
            raise FxSourceError(f"frankfurter {currency}: {exc}") from exc
        for row in rows:
            if row.base.upper() == currency and row.quote.upper() == UZS:
                return RatePoint(
                    currency=currency,
                    rate_date=row.rate_date,
                    rate_to_uzs=quantize_rate(row.rate),
                    source=FxSource.FRANKFURTER,
                )
        return None  # `[]`: nothing published yet for that date

    async def fetch_one(self, currency: str, on: date) -> RatePoint | None:
        return await self._fetch(currency, on)

    async def fetch_all(self, on: date | None = None) -> list[RatePoint]:
        semaphore = asyncio.Semaphore(_FALLBACK_CONCURRENCY)

        async def one(currency: str) -> RatePoint | FxSourceError | None:
            async with semaphore:
                try:
                    return await self._fetch(currency, on)
                except FxSourceError as exc:
                    return exc

        results = await asyncio.gather(*(one(c) for c in self.currencies))
        points = [r for r in results if isinstance(r, RatePoint)]
        errors = [r for r in results if isinstance(r, FxSourceError)]
        if not points:
            raise FxSourceError(f"frankfurter: no rates ({len(errors)} errors)")
        if errors:
            log.warning("fx.frankfurter_partial", ok=len(points), errors=[str(e) for e in errors])
        return points


def default_sources(
    http: httpx.AsyncClient, cbu_url: str, frankfurter_url: str
) -> list[RateSource]:
    """Primary first: CBU, then Frankfurter."""
    return [CbuClient(http, cbu_url), FrankfurterClient(http, frankfurter_url)]
