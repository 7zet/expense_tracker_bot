"""Recurring-rule scheduling (pure): monthly / weekly due dates, month-end handling.

A monthly rule keeps its *wanted* day (e.g. 31): in shorter months the draft comes on the last
day (28/29 Feb, 30 Apr) and the next month goes back to the 31st. Weekly days are 0 = Monday.
A rule is due at RUN_HOUR local time of its time zone on the due date.
"""

from __future__ import annotations

import calendar
from datetime import UTC, date, datetime, time, timedelta
from typing import Final
from zoneinfo import ZoneInfo

from app.domain.enums import RecurringFrequency

# Drafts are created in the morning, not at midnight.
RUN_HOUR: Final = 9
MONTH_DAYS: Final = range(1, 32)
WEEK_DAYS: Final = range(7)


def is_valid_day(frequency: RecurringFrequency, day: int) -> bool:
    days = MONTH_DAYS if frequency is RecurringFrequency.MONTHLY else WEEK_DAYS
    return day in days


def day_in_month(year: int, month: int, day: int) -> date:
    """The wanted day, clamped to the month's last day (31 → 30 Apr, 28/29 Feb)."""
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def next_due(
    frequency: RecurringFrequency, day: int, after: date, *, inclusive: bool = False
) -> date:
    """The first due date after `after` (or on it, with `inclusive=True`)."""
    if not is_valid_day(frequency, day):
        raise ValueError(f"invalid day {day} for {frequency}")
    if frequency is RecurringFrequency.WEEKLY:
        delta = (day - after.weekday()) % 7
        if delta == 0 and not inclusive:
            delta = 7
        return after + timedelta(days=delta)
    candidate = day_in_month(after.year, after.month, day)
    if candidate > after or (inclusive and candidate == after):
        return candidate
    year, month = (after.year + 1, 1) if after.month == 12 else (after.year, after.month + 1)
    return day_in_month(year, month, day)


def due_at(day: date, tz: ZoneInfo, hour: int = RUN_HOUR) -> datetime:
    """RUN_HOUR local time on `day`, as a UTC instant."""
    return datetime.combine(day, time(hour), tzinfo=tz).astimezone(UTC)


def first_run(frequency: RecurringFrequency, day: int, now: datetime, tz: ZoneInfo) -> datetime:
    """When a new rule runs first: today if today is a due day and RUN_HOUR is still ahead,
    else the next due date."""
    today = now.astimezone(tz).date()
    due = next_due(frequency, day, today, inclusive=True)
    if due == today and due_at(due, tz) <= now:
        due = next_due(frequency, day, today)
    return due_at(due, tz)


def following_run(frequency: RecurringFrequency, day: int, now: datetime, tz: ZoneInfo) -> datetime:
    """After a run: the next due date strictly after today (missed runs are not replayed)."""
    today = now.astimezone(tz).date()
    return due_at(next_due(frequency, day, today), tz)
