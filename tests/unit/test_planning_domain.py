"""Pure rules of Phase 9: budget thresholds, recurring schedules, export periods."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from app.domain.budgets import month_range, next_month_start, reached_thresholds, used_percent
from app.domain.enums import RecurringFrequency
from app.domain.export import ExportPeriod, export_range, safe_cell
from app.domain.recurring import first_run, following_run, next_due

TZ = ZoneInfo("Asia/Tashkent")
MONTHLY, WEEKLY = RecurringFrequency.MONTHLY, RecurringFrequency.WEEKLY


@pytest.mark.parametrize(
    ("spent", "expected"),
    [(0, []), (7999, []), (8000, [80]), (9999, [80]), (10000, [80, 100]), (50000, [80, 100])],
)
def test_reached_thresholds(spent: int, expected: list[int]) -> None:
    assert reached_thresholds(spent, 10000) == expected


def test_budget_helpers() -> None:
    assert used_percent(8555, 10000) == Decimal("85.6")
    assert next_month_start(date(2026, 12, 31)) == date(2027, 1, 1)
    period = month_range(date(2026, 12, 12), TZ)
    assert period.start.astimezone(UTC) == datetime(2026, 11, 30, 19, tzinfo=UTC)
    assert period.end.astimezone(UTC) == datetime(2026, 12, 31, 19, tzinfo=UTC)
    for func in (reached_thresholds, used_percent):
        with pytest.raises(ValueError, match="positive"):
            func(1, 0)


@pytest.mark.parametrize(
    ("day", "after", "expected"),
    [
        (31, date(2027, 1, 31), date(2027, 2, 28)),  # the last day of a shorter month
        (31, date(2027, 2, 28), date(2027, 3, 31)),  # and back to the 31st
        (31, date(2027, 3, 31), date(2027, 4, 30)),
        (30, date(2028, 1, 30), date(2028, 2, 29)),  # leap year
        (5, date(2026, 12, 5), date(2027, 1, 5)),  # year change
        (15, date(2026, 12, 12), date(2026, 12, 15)),
    ],
)
def test_next_monthly_due(day: int, after: date, expected: date) -> None:
    assert next_due(MONTHLY, day, after) == expected


def test_next_weekly_due() -> None:
    saturday = date(2026, 12, 12)
    assert next_due(WEEKLY, 5, saturday) == date(2026, 12, 19)
    assert next_due(WEEKLY, 5, saturday, inclusive=True) == saturday
    assert next_due(WEEKLY, 0, saturday) == date(2026, 12, 14)


@pytest.mark.parametrize(("frequency", "day"), [(MONTHLY, 0), (MONTHLY, 32), (WEEKLY, 7)])
def test_invalid_days(frequency: RecurringFrequency, day: int) -> None:
    with pytest.raises(ValueError, match="invalid day"):
        next_due(frequency, day, date(2026, 12, 12))


def test_first_and_following_run_use_the_local_morning() -> None:
    early = datetime(2026, 12, 12, 3, 0, tzinfo=UTC)  # 08:00 in Tashkent
    late = datetime(2026, 12, 12, 4, 0, tzinfo=UTC)  # 09:00
    today_run = datetime(2026, 12, 12, 4, 0, tzinfo=UTC)
    assert first_run(MONTHLY, 12, early, TZ) == today_run
    assert first_run(MONTHLY, 12, late, TZ) == datetime(2027, 1, 12, 4, 0, tzinfo=UTC)
    # A worker that was down for two months: the next run is in the future, nothing is replayed.
    assert following_run(MONTHLY, 1, late, TZ) == datetime(2027, 1, 1, 4, 0, tzinfo=UTC)
    # 22:00 UTC is already the 13th in Tashkent.
    night = datetime(2026, 12, 12, 22, 0, tzinfo=UTC)
    assert first_run(MONTHLY, 13, night, TZ) == datetime(2026, 12, 13, 4, 0, tzinfo=UTC)


def test_run_hour_survives_daylight_saving() -> None:
    berlin = ZoneInfo("Europe/Berlin")
    winter = first_run(MONTHLY, 28, datetime(2026, 2, 1, tzinfo=UTC), berlin)
    summer = first_run(MONTHLY, 28, datetime(2026, 6, 1, tzinfo=UTC), berlin)
    assert winter.astimezone(berlin).hour == summer.astimezone(berlin).hour == 9


def test_export_ranges() -> None:
    now = datetime(2026, 1, 15, 10, 0, tzinfo=TZ)

    def days(period: ExportPeriod) -> tuple[date | None, date | None]:
        start, end = export_range(period, now)
        return (start.date() if start else None, end.date() if end else None)

    assert days(ExportPeriod.THIS_MONTH) == (date(2026, 1, 1), date(2026, 2, 1))
    assert days(ExportPeriod.LAST_MONTH) == (date(2025, 12, 1), date(2026, 1, 1))
    assert days(ExportPeriod.THIS_YEAR) == (date(2026, 1, 1), date(2027, 1, 1))
    assert days(ExportPeriod.ALL) == (None, None)
    with pytest.raises(ValueError, match="timezone"):
        export_range(ExportPeriod.ALL, datetime(2026, 1, 1))  # noqa: DTZ001


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, ""), ("Evos", "Evos"), ("=1+1", "'=1+1"), ("@x", "'@x"), ("-5", "'-5"), ("+9", "'+9")],
)
def test_safe_cell(value: str | None, expected: str) -> None:
    assert safe_cell(value) == expected
