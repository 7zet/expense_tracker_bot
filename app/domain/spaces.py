"""Pure rules about spaces."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Final
from zoneinfo import ZoneInfo

from app.domain.privacy import clean_line

SPACE_NAME_MAX_LENGTH: Final = 64


class InvalidSpaceNameError(ValueError):
    pass


def normalize_space_name(name: str) -> str:
    """Collapse whitespace; a name must be 1..64 characters."""
    normalized = clean_line(name)
    if not normalized:
        raise InvalidSpaceNameError("space name must not be empty")
    if len(normalized) > SPACE_NAME_MAX_LENGTH:
        raise InvalidSpaceNameError(f"space name is longer than {SPACE_NAME_MAX_LENGTH} chars")
    return normalized


# --------------------------------------------------------------------------- descriptions
SPACE_DESCRIPTION_MAX_LENGTH: Final = 300
CLEAR_WORDS: Final = frozenset({"-", "—"})


def normalize_description(text: str | None) -> str | None:
    """Collapse whitespace; '-' or empty clears it; cut to 300 characters."""
    if text is None:
        return None
    value = clean_line(text)
    if not value or value in CLEAR_WORDS:
        return None
    return value[:SPACE_DESCRIPTION_MAX_LENGTH]


# --------------------------------------------------------------------------- trip dates
TOMORROW_WORDS: Final = frozenset({"ertaga", "tomorrow"})
TODAY_WORDS: Final = frozenset({"bugun", "today"})
_DMY: Final = re.compile(r"^(\d{1,2})[./-](\d{1,2})(?:[./-](\d{2}|\d{4}))?$")
_ISO: Final = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
TRIP_PAST_LIMIT: Final = timedelta(days=366)
TRIP_FUTURE_LIMIT: Final = timedelta(days=2 * 366)
TRIP_MAX_LENGTH: Final = timedelta(days=366)


def parse_trip_date(text: str, today: date) -> date | None:
    """'bugun' / 'ertaga' / '20.12' / '20.12.2026' / '2026-12-20' → date (future allowed).

    A day without a year that is more than half a year in the past means next year
    ('05.01' typed in December → January of the next year). Dates more than a year back or two
    years ahead are rejected (None).
    """
    value = text.strip().lower().rstrip(".")
    if value in TODAY_WORDS:
        return today
    if value in TOMORROW_WORDS:
        return today + timedelta(days=1)
    try:
        if m := _ISO.match(value):
            parsed = date(int(m[1]), int(m[2]), int(m[3]))
        elif m := _DMY.match(value):
            year = today.year if m[3] is None else int(m[3])
            if m[3] is not None and len(m[3]) == 2:
                year += 2000
            parsed = date(year, int(m[2]), int(m[1]))
            if m[3] is None and parsed < today - timedelta(days=183):
                parsed = parsed.replace(year=year + 1)
        else:
            return None
    except ValueError:
        return None
    if parsed < today - TRIP_PAST_LIMIT or parsed > today + TRIP_FUTURE_LIMIT:
        return None
    return parsed


def trip_bounds(start: date, end: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """Local days [start, end] → aware UTC instants [start 00:00, the day after `end` 00:00).

    The trip is over (and is auto-archived) once `ends_at` has passed — i.e. at local midnight
    after the last day, in the time zone of the user who created it.
    """
    if end < start:
        raise ValueError("end before start")
    if end - start > TRIP_MAX_LENGTH:
        raise ValueError("trip too long")
    starts_at = datetime.combine(start, time.min, tzinfo=tz).astimezone(UTC)
    ends_at = datetime.combine(end + timedelta(days=1), time.min, tzinfo=tz).astimezone(UTC)
    return starts_at, ends_at
