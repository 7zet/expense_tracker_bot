"""Report periods and user-typed dates (pure, timezone-aware)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Final
from zoneinfo import ZoneInfo


class Period(StrEnum):
    TODAY = "today"
    WEEK = "week"
    MONTH = "month"


@dataclass(frozen=True, slots=True)
class PeriodRange:
    """Half-open range [start, end) of aware datetimes."""

    start: datetime
    end: datetime


def _midnight(moment: datetime) -> datetime:
    return moment.replace(hour=0, minute=0, second=0, microsecond=0)


def _add_months(day: date, months: int) -> date:
    month_index = day.month - 1 + months
    return day.replace(year=day.year + month_index // 12, month=month_index % 12 + 1, day=1)


def period_start(period: Period, now_local: datetime) -> datetime:
    today = _midnight(now_local)
    if period is Period.TODAY:
        return today
    if period is Period.WEEK:  # weeks start on Monday
        return today - timedelta(days=today.weekday())
    return today.replace(day=1)


def previous_period_start(period: Period, start: datetime) -> datetime:
    if period is Period.TODAY:
        return start - timedelta(days=1)
    if period is Period.WEEK:
        return start - timedelta(days=7)
    prev = _add_months(start.date(), -1)
    return start.replace(year=prev.year, month=prev.month, day=1)


def current_and_previous(period: Period, now_local: datetime) -> tuple[PeriodRange, PeriodRange]:
    """The period so far, and the same elapsed span of the previous period.

    Comparing "1–10 December" with "1–10 November" (not with the whole of November) keeps the
    delta meaningful in the middle of a period. `now_local` must be timezone-aware.
    """
    if now_local.tzinfo is None:
        raise ValueError("now_local must be timezone-aware")
    start = period_start(period, now_local)
    prev_start = previous_period_start(period, start)
    elapsed = now_local - start
    prev_end = min(prev_start + elapsed, start)
    return PeriodRange(start, now_local), PeriodRange(prev_start, prev_end)


# Longest custom range a report may cover (Mini App date filter).
MAX_RANGE_DAYS: Final = 366


def day_range(first: date, last: date, tz: ZoneInfo) -> PeriodRange:
    """[local midnight of `first`, local midnight after `last`) as aware datetimes."""
    if last < first:
        raise ValueError("last day is before the first day")
    if (last - first).days + 1 > MAX_RANGE_DAYS:
        raise ValueError(f"a range may cover at most {MAX_RANGE_DAYS} days")
    start = datetime(first.year, first.month, first.day, tzinfo=tz)
    after = last + timedelta(days=1)
    return PeriodRange(start, datetime(after.year, after.month, after.day, tzinfo=tz))


def preceding_range(current: PeriodRange) -> PeriodRange:
    """The span of the same length right before `current` (comparison for custom ranges)."""
    return PeriodRange(current.start - (current.end - current.start), current.start)


def days_between(start: datetime, end: datetime, tz: ZoneInfo) -> list[date]:
    """Local calendar days touched by [start, end) — the x axis of a daily trend."""
    first = start.astimezone(tz).date()
    last = (end - timedelta(microseconds=1)).astimezone(tz).date() if end > start else first
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def percent_change(current: int, previous: int) -> Decimal | None:
    """+25.0 for 100 → 125. None when there is nothing to compare with."""
    if previous == 0:
        return None
    change = (Decimal(current) - Decimal(previous)) * 100 / Decimal(previous)
    return change.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


# --------------------------------------------------------------------------- user dates
TODAY_WORDS: Final = frozenset({"bugun", "today"})
YESTERDAY_WORDS: Final = frozenset({"kecha", "yesterday"})
_DMY: Final = re.compile(r"^(\d{1,2})[./-](\d{1,2})(?:[./-](\d{2}|\d{4}))?$")
_ISO: Final = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")


def parse_user_date(text: str, today: date) -> date | None:
    """'bugun' / 'kecha' / '05.12' / '5.12.2026' / '05/12/26' / '2026-12-05' → date.

    Dates in the future or more than ~5 years back are rejected (None).
    """
    value = text.strip().lower().rstrip(".")
    if value in TODAY_WORDS:
        return today
    if value in YESTERDAY_WORDS:
        return today - timedelta(days=1)
    try:
        if m := _ISO.match(value):
            parsed = date(int(m[1]), int(m[2]), int(m[3]))
        elif m := _DMY.match(value):
            year = today.year if m[3] is None else int(m[3])
            if m[3] is not None and len(m[3]) == 2:
                year += 2000
            parsed = date(year, int(m[2]), int(m[1]))
            if m[3] is None and parsed > today:  # '28.12' typed on 3 January → last year
                parsed = parsed.replace(year=year - 1)
        else:
            return None
    except ValueError:
        return None
    if parsed > today or parsed < today - timedelta(days=5 * 366):
        return None
    return parsed
