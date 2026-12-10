from decimal import ROUND_DOWN, ROUND_HALF_EVEN, Decimal

import pytest

from app.domain.money import (
    MINOR_UNITS,
    InexactAmountError,
    Money,
    UnknownCurrencyError,
    from_minor,
    minor_units,
    normalize_currency,
    quantize,
    to_decimal,
    to_minor,
)

REQUIRED = ("UZS", "USD", "EUR", "RUB", "KZT", "GBP", "CNY", "TRY")


@pytest.mark.parametrize("code", REQUIRED)
def test_required_currencies_have_two_minor_digits(code: str) -> None:
    assert MINOR_UNITS[code] == 2


def test_zero_decimal_currency() -> None:
    assert minor_units("JPY") == 0
    assert to_minor(Decimal(500), "JPY") == 500
    assert from_minor(500, "JPY") == Decimal("500")


@pytest.mark.parametrize("raw", ["usd", " Usd ", "USD"])
def test_normalize_currency(raw: str) -> None:
    assert normalize_currency(raw) == "USD"


@pytest.mark.parametrize("raw", ["", "XXX", "US", "dollar"])
def test_unknown_currency(raw: str) -> None:
    with pytest.raises(UnknownCurrencyError):
        normalize_currency(raw)
    with pytest.raises(UnknownCurrencyError):
        to_minor(Decimal(1), raw)


@pytest.mark.parametrize(
    ("amount", "currency", "expected"),
    [
        (Decimal("12.34"), "USD", 1234),
        (Decimal("45000"), "UZS", 4_500_000),
        (Decimal("0.01"), "EUR", 1),
        (Decimal("-3.50"), "GBP", -350),
        (Decimal("1.5"), "TRY", 150),
        (7, "RUB", 700),
        ("8000000", "UZS", 800_000_000),
        (Decimal("0"), "KZT", 0),
        (Decimal("99999999999.99"), "CNY", 9_999_999_999_999),
    ],
)
def test_to_minor(amount: Decimal | int | str, currency: str, expected: int) -> None:
    result = to_minor(amount, currency)
    assert result == expected
    assert isinstance(result, int)


def test_to_minor_rejects_inexact_by_default() -> None:
    with pytest.raises(InexactAmountError):
        to_minor(Decimal("1.005"), "USD")


def test_to_minor_rounding_modes() -> None:
    assert to_minor(Decimal("1.005"), "USD", rounding="ROUND_HALF_UP") == 101
    assert to_minor(Decimal("1.005"), "USD", rounding=ROUND_HALF_EVEN) == 100
    assert to_minor(Decimal("1.009"), "USD", rounding=ROUND_DOWN) == 100
    assert to_minor(Decimal("-1.005"), "USD", rounding="ROUND_HALF_UP") == -101


def test_to_minor_accepts_trailing_zeros() -> None:
    assert to_minor(Decimal("1.2300"), "USD") == 123


@pytest.mark.parametrize(
    ("minor", "currency", "expected"),
    [
        (1234, "USD", "12.34"),
        (4_500_000, "UZS", "45000.00"),
        (-1, "EUR", "-0.01"),
        (0, "RUB", "0.00"),
    ],
)
def test_from_minor(minor: int, currency: str, expected: str) -> None:
    value = from_minor(minor, currency)
    assert value == Decimal(expected)
    assert str(value) == expected


@pytest.mark.parametrize("bad", [1.5, True, "1.0", None])
def test_from_minor_rejects_non_int(bad: object) -> None:
    with pytest.raises(TypeError):
        from_minor(bad, "USD")  # type: ignore[arg-type]


@pytest.mark.parametrize("value", ["0.00", "0.01", "12.34", "45000.00", "-7.10"])
def test_round_trip(value: str) -> None:
    assert from_minor(to_minor(Decimal(value), "USD"), "USD") == Decimal(value)


@pytest.mark.parametrize("bad", [1.5, 0.1, True])
def test_float_and_bool_are_rejected(bad: object) -> None:
    with pytest.raises(TypeError):
        to_decimal(bad)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        to_minor(bad, "USD")  # type: ignore[arg-type]


def test_to_decimal_rejects_other_types() -> None:
    with pytest.raises(TypeError):
        to_decimal([1])  # type: ignore[arg-type]


@pytest.mark.parametrize("bad", ["abc", "", "1,5"])
def test_to_decimal_rejects_garbage_strings(bad: str) -> None:
    with pytest.raises(ValueError, match="not a number"):
        to_decimal(bad)


@pytest.mark.parametrize("bad", ["NaN", "Infinity", Decimal("-Infinity")])
def test_to_decimal_rejects_non_finite(bad: str | Decimal) -> None:
    with pytest.raises(ValueError, match="finite"):
        to_decimal(bad)


def test_quantize() -> None:
    assert quantize(Decimal("2.345"), "USD") == Decimal("2.35")
    assert quantize(Decimal("2.5"), "JPY") == Decimal("3")
    assert quantize("2.345", "USD", ROUND_DOWN) == Decimal("2.34")


class TestMoney:
    def test_of_and_amount(self) -> None:
        money = Money.of("45000", "uzs")
        assert money.amount_minor == 4_500_000
        assert money.currency == "UZS"
        assert money.amount == Decimal("45000.00")
        assert str(money) == "45000.00 UZS"

    def test_rejects_non_int_minor(self) -> None:
        with pytest.raises(TypeError):
            Money(1.5, "USD")  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            Money(True, "USD")

    def test_rejects_unknown_currency(self) -> None:
        with pytest.raises(UnknownCurrencyError):
            Money(1, "ABC")

    def test_arithmetic(self) -> None:
        a, b = Money.of("10.50", "USD"), Money.of("0.75", "USD")
        assert a + b == Money(1125, "USD")
        assert a - b == Money(975, "USD")
        assert -a == Money(-1050, "USD")

    def test_currency_mismatch(self) -> None:
        with pytest.raises(ValueError, match="mismatch"):
            _ = Money(1, "USD") + Money(1, "EUR")
        with pytest.raises(ValueError, match="mismatch"):
            _ = Money(1, "USD") - Money(1, "EUR")

    def test_is_immutable_and_hashable(self) -> None:
        money = Money(1, "USD")
        with pytest.raises(AttributeError):
            money.amount_minor = 2  # type: ignore[misc]
        assert {money, Money(1, "USD")} == {money}

    def test_convert(self) -> None:
        # 3 USD at 12 850.55 UZS per USD
        assert Money.of("3", "USD").convert(Decimal("12850.55"), "UZS") == Money.of(
            "38551.65", "UZS"
        )
        # rounding half-up to the target minor unit
        assert Money.of("0.01", "USD").convert("0.333", "EUR") == Money(0, "EUR")
        assert Money.of("0.03", "USD").convert("0.5", "EUR") == Money(2, "EUR")

    @pytest.mark.parametrize("rate", [Decimal(0), Decimal(-1)])
    def test_convert_rejects_non_positive_rate(self, rate: Decimal) -> None:
        with pytest.raises(ValueError, match="positive"):
            Money(100, "USD").convert(rate, "UZS")

    def test_convert_rejects_float_rate(self) -> None:
        with pytest.raises(TypeError):
            Money(100, "USD").convert(1.1, "UZS")  # type: ignore[arg-type]
