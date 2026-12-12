"""Money arithmetic. Amounts are `Decimal` in code and integer minor units in storage.

`float` is rejected everywhere — binary floating point cannot represent most decimal amounts.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from types import MappingProxyType
from typing import Final

# ISO 4217 minor units (number of digits after the decimal point).
MINOR_UNITS: Final = MappingProxyType(
    {
        "UZS": 2,  # so'm / tiyin
        "USD": 2,
        "EUR": 2,
        "RUB": 2,
        "KZT": 2,
        "GBP": 2,
        "CNY": 2,
        "TRY": 2,
        "CHF": 2,
        "AED": 2,
        "KGS": 2,
        "TJS": 2,
        "JPY": 0,
        "KRW": 0,
    }
)

SUPPORTED_CURRENCIES: Final = frozenset(MINOR_UNITS)

# Largest amount of one record, in its own currency. In every supported currency it still fits
# BIGINT minor units after conversion into so'm (1e12 * ~17 000 * 100 < 9.2e18).
MAX_AMOUNT: Final = Decimal(10) ** 12

AmountLike = Decimal | int | str


class UnknownCurrencyError(ValueError):
    def __init__(self, currency: str) -> None:
        self.currency = currency
        super().__init__(f"unknown or unsupported currency: {currency!r}")


class InexactAmountError(ValueError):
    """The amount has more fractional digits than the currency allows."""


def normalize_currency(currency: str) -> str:
    """Upper-case and validate an ISO 4217 code."""
    code = currency.strip().upper()
    if code not in MINOR_UNITS:
        raise UnknownCurrencyError(currency)
    return code


def minor_units(currency: str) -> int:
    return MINOR_UNITS[normalize_currency(currency)]


def to_decimal(amount: AmountLike) -> Decimal:
    """Convert to `Decimal`, refusing `float` (and `bool`) outright."""
    if isinstance(amount, bool | float):
        raise TypeError(f"use Decimal, int or str for money, not {type(amount).__name__}")
    if isinstance(amount, Decimal):
        value = amount
    elif isinstance(amount, int):
        value = Decimal(amount)
    elif isinstance(amount, str):
        try:
            value = Decimal(amount.strip())
        except InvalidOperation as exc:
            raise ValueError(f"not a number: {amount!r}") from exc
    else:
        raise TypeError(f"unsupported amount type: {type(amount).__name__}")
    if not value.is_finite():
        raise ValueError(f"amount must be finite: {amount!r}")
    return value


def quantize(amount: AmountLike, currency: str, rounding: str = ROUND_HALF_UP) -> Decimal:
    """Round to the currency's minor unit (e.g. 2 digits for USD, 0 for JPY)."""
    exp = Decimal(1).scaleb(-minor_units(currency))
    return to_decimal(amount).quantize(exp, rounding=rounding)


def to_minor(amount: AmountLike, currency: str, *, rounding: str | None = None) -> int:
    """`Decimal("12.34")`, "USD" → 1234.

    With `rounding=None` (default) an amount that does not fit the minor unit exactly raises
    :class:`InexactAmountError`; pass a `decimal` rounding mode to round instead.
    """
    value = to_decimal(amount)
    digits = minor_units(currency)
    if rounding is None:
        if value != quantize(value, currency):
            raise InexactAmountError(f"{value} has more than {digits} fractional digits")
        scaled = value.scaleb(digits)
    else:
        scaled = quantize(value, currency, rounding).scaleb(digits)
    return int(scaled)


def from_minor(amount_minor: int, currency: str) -> Decimal:
    """1234, "USD" → `Decimal("12.34")`."""
    if isinstance(amount_minor, bool) or not isinstance(amount_minor, int):
        raise TypeError("amount_minor must be int")
    digits = minor_units(currency)
    return Decimal(amount_minor).scaleb(-digits).quantize(Decimal(1).scaleb(-digits))


@dataclass(frozen=True, slots=True)
class Money:
    """An exact amount in minor units of one currency."""

    amount_minor: int
    currency: str

    def __post_init__(self) -> None:
        if isinstance(self.amount_minor, bool) or not isinstance(self.amount_minor, int):
            raise TypeError("amount_minor must be int")
        object.__setattr__(self, "currency", normalize_currency(self.currency))

    @classmethod
    def of(cls, amount: AmountLike, currency: str, *, rounding: str | None = None) -> Money:
        return cls(to_minor(amount, currency, rounding=rounding), currency)

    @property
    def amount(self) -> Decimal:
        return from_minor(self.amount_minor, self.currency)

    def _check_same_currency(self, other: Money) -> None:
        if self.currency != other.currency:
            raise ValueError(f"currency mismatch: {self.currency} vs {other.currency}")

    def __add__(self, other: Money) -> Money:
        self._check_same_currency(other)
        return Money(self.amount_minor + other.amount_minor, self.currency)

    def __sub__(self, other: Money) -> Money:
        self._check_same_currency(other)
        return Money(self.amount_minor - other.amount_minor, self.currency)

    def __neg__(self) -> Money:
        return Money(-self.amount_minor, self.currency)

    def convert(self, rate: AmountLike, to_currency: str) -> Money:
        """Convert with `rate` = units of `to_currency` per 1 unit of this currency.

        The result is rounded half-up to the target currency's minor unit.
        """
        rate_value = to_decimal(rate)
        if rate_value <= 0:
            raise ValueError("rate must be positive")
        return Money.of(self.amount * rate_value, to_currency, rounding=ROUND_HALF_UP)

    def __str__(self) -> str:
        return f"{self.amount} {self.currency}"
