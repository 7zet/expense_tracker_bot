"""CBU and Frankfurter clients against recorded real responses (no network)."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

import httpx
import pytest
from pydantic import ValidationError

from app.domain.fx import FxSource
from app.services.fx import CbuClient, FrankfurterClient, FxSourceError
from app.services.fx.schemas import CbuRate, FrankfurterRate
from tests.fx_helpers import (
    CBU_URL,
    FRANKFURTER_URL,
    fixture_bytes,
    frankfurter_pairs,
    json_response,
    mock_http,
)


# ----------------------------------------------------------------------------- schemas
def test_cbu_row_shape_from_real_response() -> None:
    rows = json.loads(fixture_bytes("cbu_latest_2026-12-11.json"))
    assert len(rows) == 74
    usd = CbuRate.model_validate(rows[0])
    assert (usd.ccy, usd.code, usd.nominal) == ("USD", "840", 1)
    assert usd.rate == Decimal("12147.71")
    assert usd.diff == Decimal("26.31")
    assert usd.rate_date == date(2026, 12, 11)


def test_cbu_row_rejects_float_and_bad_values() -> None:
    row = {"Code": "840", "Ccy": "USD", "Nominal": "1", "Rate": 1.5, "Date": "11.12.2026"}
    with pytest.raises(ValidationError, match="float"):
        CbuRate.model_validate(row)
    with pytest.raises(ValidationError):
        CbuRate.model_validate({**row, "Rate": "0"})
    with pytest.raises(ValidationError):
        CbuRate.model_validate({**row, "Rate": "1", "Nominal": "0"})


def test_frankfurter_row_shape() -> None:
    [row] = json.loads(fixture_bytes("frankfurter_usd_uzs_latest.json"), parse_float=Decimal)
    rate = FrankfurterRate.model_validate(row)
    assert (rate.base, rate.quote, rate.rate) == ("USD", "UZS", Decimal("12147.71"))
    with pytest.raises(ValidationError, match="float"):
        FrankfurterRate.model_validate({**row, "rate": 1.5})


# ----------------------------------------------------------------------------- CBU
def cbu_handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path.removeprefix("/uz/arkhiv-kursov-valyut/json/")
    routes = {
        "": "cbu_latest_2026-12-11.json",
        "all/2026-12-06/": "cbu_all_2026-12-06_sunday.json",
        "all/2026-12-10/": "cbu_all_2026-12-10.json",
        "USD/2026-12-06/": "cbu_usd_2026-12-06_sunday.json",
        "XYZ/2026-12-06/": "cbu_unknown_currency.json",
    }
    if path in routes:
        return json_response(fixture_bytes(routes[path]))
    return httpx.Response(404)


async def test_cbu_latest_applies_nominal() -> None:
    async with mock_http(cbu_handler) as http:
        points = {p.currency: p for p in await CbuClient(http, CBU_URL).fetch_all()}
    assert len(points) == 74
    assert points["USD"].rate_to_uzs == Decimal("12147.71")
    assert points["USD"].rate_date == date(2026, 12, 11)
    assert points["USD"].source is FxSource.CBU
    assert points["IDR"].rate_to_uzs == Decimal("0.661")  # "6.61" per 10 IDR
    assert points["VND"].rate_to_uzs == Decimal("0.467")


async def test_cbu_weekend_returns_last_published_rate() -> None:
    async with mock_http(cbu_handler) as http:
        client = CbuClient(http, CBU_URL)
        points = await client.fetch_all(date(2026, 12, 6))  # Sunday
        usd = await client.fetch_one("USD", date(2026, 12, 6))
    assert {p.rate_date for p in points} == {date(2026, 12, 5)}  # Saturday's publication
    assert usd is not None
    assert (usd.rate_date, usd.rate_to_uzs) == (date(2026, 12, 5), Decimal("12084.47"))


async def test_cbu_unknown_currency_is_none() -> None:
    async with mock_http(cbu_handler) as http:
        assert await CbuClient(http, CBU_URL).fetch_one("XYZ", date(2026, 12, 6)) is None


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500),
        httpx.Response(404),
        json_response("<html>maintenance</html>"),
        json_response('{"error": "nope"}'),
        json_response("[]"),
        json_response('[{"Ccy": "USD"}]'),
    ],
)
async def test_cbu_errors(response: httpx.Response) -> None:
    async with mock_http(lambda request: response) as http:
        with pytest.raises(FxSourceError):
            await CbuClient(http, CBU_URL).fetch_all()


async def test_cbu_network_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out", request=request)

    async with mock_http(handler) as http:
        with pytest.raises(FxSourceError, match="ConnectTimeout"):
            await CbuClient(http, CBU_URL).fetch_one("USD", date(2026, 12, 6))


async def test_cbu_skips_one_bad_row() -> None:
    rows = json.loads(fixture_bytes("cbu_latest_2026-12-11.json"))
    rows[1]["Rate"] = "n/a"
    async with mock_http(lambda request: json_response(json.dumps(rows))) as http:
        points = await CbuClient(http, CBU_URL).fetch_all()
    assert len(points) == 73
    assert "EUR" not in {p.currency for p in points}


# ----------------------------------------------------------------------------- Frankfurter
def frankfurter_handler(request: httpx.Request) -> httpx.Response:
    pairs = frankfurter_pairs()
    base = request.url.params.get("base", "")
    assert request.url.params.get("quotes") == "UZS"
    if base == "XYZ":
        return json_response(fixture_bytes("frankfurter_invalid_currency_422.json"), status=422)
    if request.url.params.get("date") == "2030-01-01":
        return json_response(fixture_bytes("frankfurter_future_empty.json"))
    if base in pairs:
        return json_response(pairs[base])
    return json_response(fixture_bytes("frankfurter_invalid_currency_422.json"), status=422)


async def test_frankfurter_fetch_one() -> None:
    async with mock_http(frankfurter_handler) as http:
        client = FrankfurterClient(http, FRANKFURTER_URL)
        usd = await client.fetch_one("USD", date(2026, 12, 10))
        idr = await client.fetch_one("IDR", date(2026, 12, 10))
    assert usd is not None
    assert idr is not None
    assert (usd.rate_to_uzs, usd.rate_date) == (Decimal("12121.4"), date(2026, 12, 10))
    assert usd.source is FxSource.FRANKFURTER
    assert idr.rate_to_uzs == Decimal("0.66")  # nominal already applied by Frankfurter


async def test_frankfurter_sends_date_and_pair() -> None:
    seen: list[httpx.URL] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url)
        return json_response(fixture_bytes("frankfurter_kzt_uzs_2026-12-06_sunday.json"))

    async with mock_http(handler) as http:
        kzt = await FrankfurterClient(http, FRANKFURTER_URL).fetch_one("KZT", date(2026, 12, 6))
    assert dict(seen[0].params) == {"base": "KZT", "quotes": "UZS", "date": "2026-12-06"}
    assert kzt is not None
    assert kzt.rate_date == date(2026, 12, 5)  # Saturday's publication for a Sunday
    assert kzt.rate_to_uzs == Decimal("26.36")


async def test_frankfurter_unknown_and_empty() -> None:
    async with mock_http(frankfurter_handler) as http:
        client = FrankfurterClient(http, FRANKFURTER_URL)
        assert await client.fetch_one("XYZ", date(2026, 12, 10)) is None
        assert await client.fetch_one("USD", date(2030, 1, 1)) is None


async def test_frankfurter_fetch_all_uses_tracked_currencies() -> None:
    async with mock_http(frankfurter_handler) as http:
        client = FrankfurterClient(http, FRANKFURTER_URL, currencies=["USD", "EUR", "XYZ"])
        points = await client.fetch_all()
    assert {p.currency for p in points} == {"USD", "EUR"}


async def test_frankfurter_partial_and_total_failure() -> None:
    def partial(request: httpx.Request) -> httpx.Response:
        if request.url.params["base"] == "EUR":
            return httpx.Response(503)
        return frankfurter_handler(request)

    async with mock_http(partial) as http:
        points = await FrankfurterClient(http, FRANKFURTER_URL, ["USD", "EUR"]).fetch_all()
    assert [p.currency for p in points] == ["USD"]

    async with mock_http(lambda request: httpx.Response(503)) as http:
        with pytest.raises(FxSourceError, match="no rates"):
            await FrankfurterClient(http, FRANKFURTER_URL, ["USD", "EUR"]).fetch_all()


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500),
        json_response("not json"),
        json_response('{"a": 1}'),
        json_response('[{"date": "2026-12-10", "base": "USD"}]'),
    ],
)
async def test_frankfurter_errors(response: httpx.Response) -> None:
    async with mock_http(lambda request: response) as http:
        with pytest.raises(FxSourceError):
            await FrankfurterClient(http, FRANKFURTER_URL).fetch_one("USD", date(2026, 12, 10))
