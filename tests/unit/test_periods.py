from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from app.domain.periods import (
    Period,
    current_and_previous,
    parse_user_date,
    percent_change,
    period_start,
)

TZ = ZoneInfo("Asia/Tashkent")
NOW = datetime(2026, 12, 10, 15, 30, tzinfo=TZ)  # Thursday


def test_today_range() -> None:
    current, previous = current_and_previous(Period.TODAY, NOW)
    assert current.start == datetime(2026, 12, 10, tzinfo=TZ)
    assert current.end == NOW
    assert previous.start == datetime(2026, 12, 9, tzinfo=TZ)
    assert previous.end == datetime(2026, 12, 9, 15, 30, tzinfo=TZ)


def test_week_starts_on_monday() -> None:
    current, previous = current_and_previous(Period.WEEK, NOW)
    assert current.start == datetime(2026, 12, 7, tzinfo=TZ)
    assert previous.start == datetime(2026, 11, 30, tzinfo=TZ)
    assert previous.end - previous.start == current.end - current.start


def test_month_compares_same_elapsed_span() -> None:
    current, previous = current_and_previous(Period.MONTH, NOW)
    assert current.start == datetime(2026, 12, 1, tzinfo=TZ)
    assert previous.start == datetime(2026, 11, 1, tzinfo=TZ)
    assert previous.end == datetime(2026, 11, 10, 15, 30, tzinfo=TZ)


def test_month_previous_is_capped_at_period_start() -> None:
    # 31 March: the "same span" of February would run into March.
    now = datetime(2026, 3, 31, 12, 0, tzinfo=TZ)
    current, previous = current_and_previous(Period.MONTH, now)
    assert previous.start == datetime(2026, 2, 1, tzinfo=TZ)
    assert previous.end == current.start


def test_january_previous_is_december() -> None:
    now = datetime(2027, 1, 5, tzinfo=TZ)
    assert period_start(Period.MONTH, now) == datetime(2027, 1, 1, tzinfo=TZ)
    _, previous = current_and_previous(Period.MONTH, now)
    assert previous.start == datetime(2026, 12, 1, tzinfo=TZ)


def test_naive_now_is_rejected() -> None:
    with pytest.raises(ValueError, match="aware"):
        current_and_previous(Period.TODAY, datetime(2026, 1, 1))  # noqa: DTZ001


def test_timezone_matters() -> None:
    utc_now = datetime(2026, 12, 10, 20, 0, tzinfo=UTC)  # already 11 Dec in Tashkent
    current, _ = current_and_previous(Period.TODAY, utc_now.astimezone(TZ))
    assert current.start.date() == date(2026, 12, 11)
    assert current.start.astimezone(UTC) == datetime(2026, 12, 10, 19, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("current", "previous", "expected"),
    [
        (125, 100, Decimal("25.0")),
        (50, 100, Decimal("-50.0")),
        (100, 100, Decimal("0.0")),
        (1, 3, Decimal("-66.7")),
        (10, 0, None),
        (0, 0, None),
    ],
)
def test_percent_change(current: int, previous: int, expected: Decimal | None) -> None:
    assert percent_change(current, previous) == expected


TODAY = date(2026, 12, 10)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("bugun", TODAY),
        ("Today", TODAY),
        ("kecha", TODAY - timedelta(days=1)),
        ("yesterday", TODAY - timedelta(days=1)),
        ("05.12", date(2026, 12, 5)),
        ("5.12.2026", date(2026, 12, 5)),
        ("05/12/26", date(2026, 12, 5)),
        ("2026-12-05", date(2026, 12, 5)),
        ("28.12", date(2025, 12, 28)),  # day/month in the future → last year
        ("11.12.2026", None),  # future
        ("31.02", None),
        ("2010-01-01", None),  # too old
        ("tomorrow", None),
        ("", None),
    ],
)
def test_parse_user_date(text: str, expected: date | None) -> None:
    assert parse_user_date(text, TODAY) == expected
