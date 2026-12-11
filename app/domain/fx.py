"""Pure FX logic: rate normalisation (CBU "Nominal"), cross rates and the CBU calendar day.

Rates are always "units of UZS per 1 unit of the currency" (`rate_to_uzs`) and always `Decimal`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Final
from zoneinfo import ZoneInfo

from app.domain.money import to_decimal

UZS: Final = "UZS"
# CBU publishes rates per calendar day in Tashkent, whatever the user's own time zone is.
CBU_TIMEZONE: Final = ZoneInfo("Asia/Tashkent")
# Stored precision of rates (matches `fx_rates.rate_to_uzs` and `transactions.fx_rate`).
RATE_SCALE: Final = 10
_RATE_EXP: Final = Decimal(1).scaleb(-RATE_SCALE)

# Shown by /kurs, in this order.
MAIN_CURRENCIES: Final = ("USD", "EUR", "RUB", "KZT", "CNY", "GBP")


class FxSource(StrEnum):
    CBU = "cbu"
    FRANKFURTER = "frankfurter"
    SAME_CURRENCY = "same_currency"


@dataclass(frozen=True, slots=True)
class RatePoint:
    """One published rate: `rate_to_uzs` UZS for 1 unit of `currency` on `rate_date`."""

    currency: str
    rate_date: date
    rate_to_uzs: Decimal
    source: FxSource


def quantize_rate(rate: Decimal) -> Decimal:
    return rate.quantize(_RATE_EXP, rounding=ROUND_HALF_UP)


def per_unit(rate: Decimal | int | str, nominal: int) -> Decimal:
    """CBU quotes some currencies per 10 or 100 units: Rate 6.61 for Nominal 10 → 0.661."""
    if isinstance(nominal, bool) or not isinstance(nominal, int) or nominal <= 0:
        raise ValueError(f"nominal must be a positive int, got {nominal!r}")
    value = to_decimal(rate)
    if value <= 0:
        raise ValueError(f"rate must be positive, got {rate!r}")
    return quantize_rate(value / nominal)


def cross_rate(from_to_uzs: Decimal, to_to_uzs: Decimal) -> Decimal:
    """Units of the target currency per 1 unit of the source, both given against UZS.

    USD→EUR with USD=12147.71 and EUR=13193.63 UZS: 12147.71 / 13193.63 ≈ 0.9207.
    """
    if from_to_uzs <= 0 or to_to_uzs <= 0:
        raise ValueError("rates must be positive")
    return quantize_rate(to_decimal(from_to_uzs) / to_decimal(to_to_uzs))


def fx_day(moment: datetime) -> date:
    """The CBU calendar day (Tashkent) a moment belongs to."""
    if moment.tzinfo is None:
        raise ValueError("fx_day needs an aware datetime")
    return moment.astimezone(CBU_TIMEZONE).date()
