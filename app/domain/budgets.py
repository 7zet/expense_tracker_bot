"""Budget math (pure): monthly periods, thresholds and progress (CLAUDE.md §2.6)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Final
from zoneinfo import ZoneInfo

from app.domain.periods import PeriodRange

# Warnings at 80 % and 100 % of the limit, each sent once per budget and period.
THRESHOLDS: Final = (80, 100)


def month_start(day: date) -> date:
    return day.replace(day=1)


def next_month_start(day: date) -> date:
    first = month_start(day)
    return (
        first.replace(year=first.year + 1, month=1)
        if first.month == 12
        else first.replace(month=first.month + 1)
    )


def month_range(day: date, tz: ZoneInfo) -> PeriodRange:
    """[local midnight of the 1st, local midnight of the next 1st) of `day`'s month."""
    first, after = month_start(day), next_month_start(day)
    return PeriodRange(
        datetime(first.year, first.month, first.day, tzinfo=tz),
        datetime(after.year, after.month, after.day, tzinfo=tz),
    )


def reached_thresholds(spent_minor: int, limit_minor: int) -> list[int]:
    """Thresholds (in %) that `spent` has reached: [], [80] or [80, 100]."""
    if limit_minor <= 0:
        raise ValueError("limit must be positive")
    return [t for t in THRESHOLDS if spent_minor * 100 >= limit_minor * t]


def used_percent(spent_minor: int, limit_minor: int) -> Decimal:
    """Share of the limit used, one decimal place (may exceed 100)."""
    if limit_minor <= 0:
        raise ValueError("limit must be positive")
    pct = Decimal(spent_minor) * 100 / Decimal(limit_minor)
    return pct.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
