from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.domain.fx import CBU_TIMEZONE, cross_rate, fx_day, per_unit, quantize_rate
from app.domain.money import Money


@pytest.mark.parametrize(
    ("rate", "nominal", "expected"),
    [
        ("12147.71", 1, Decimal("12147.71")),
        ("6.61", 10, Decimal("0.661")),  # IDR is quoted per 10 units
        ("0.06", 10, Decimal("0.006")),  # IRR
        (Decimal("4.67"), 10, Decimal("0.467")),  # VND
        ("100", 100, Decimal("1")),
    ],
)
def test_per_unit_applies_nominal(rate: str, nominal: int, expected: Decimal) -> None:
    assert per_unit(rate, nominal) == expected


@pytest.mark.parametrize("nominal", [0, -1, True])
def test_per_unit_rejects_bad_nominal(nominal: int) -> None:
    with pytest.raises(ValueError, match="nominal"):
        per_unit("1", nominal)


def test_per_unit_rejects_bad_rate() -> None:
    with pytest.raises(ValueError, match="positive"):
        per_unit("0", 1)
    with pytest.raises(TypeError):
        per_unit(1.5, 1)  # type: ignore[arg-type]


def test_cross_rate_goes_through_uzs() -> None:
    # 1 USD = 12147.71 UZS, 1 EUR = 13193.63 UZS → 1 USD = 0.9207... EUR
    assert cross_rate(Decimal("12147.71"), Decimal("13193.63")) == Decimal("0.9207253804")
    assert cross_rate(Decimal(1), Decimal("12147.71")) == Decimal("0.0000823200")
    with pytest.raises(ValueError, match="positive"):
        cross_rate(Decimal(0), Decimal(1))


def test_quantize_rate_has_ten_places() -> None:
    assert quantize_rate(Decimal("1") / Decimal("3")) == Decimal("0.3333333333")


def test_conversion_math_is_exact_decimal() -> None:
    # 25 USD at 12147.71 = 303 692.75 so'm, rounded half-up to tiyin.
    assert Money.of("25", "USD").convert(Decimal("12147.71"), "UZS") == Money(30369275, "UZS")
    # 0.01 USD at 12147.71 = 121.4771 so'm → 121.48
    assert Money(1, "USD").convert(Decimal("12147.71"), "UZS").amount == Decimal("121.48")
    # 100 000 so'm → USD at the cross rate
    assert Money.of("100000", "UZS").convert(Decimal("0.0000823200"), "USD").amount == Decimal(
        "8.23"
    )


def test_fx_day_uses_tashkent_calendar() -> None:
    assert CBU_TIMEZONE.key == "Asia/Tashkent"
    # 19:30 UTC is already 00:30 next day in Tashkent (UTC+5).
    assert fx_day(datetime(2026, 12, 10, 19, 30, tzinfo=UTC)) == date(2026, 12, 11)
    assert fx_day(datetime(2026, 12, 10, 18, 59, tzinfo=UTC)) == date(2026, 12, 10)
    with pytest.raises(ValueError, match="aware"):
        fx_day(datetime(2026, 12, 10, 12, 0))  # noqa: DTZ001 - naive on purpose
