"""CSV export helpers (pure): periods and spreadsheet-safe cells."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Final

from app.domain.budgets import month_start, next_month_start

# Spreadsheet apps run a cell starting with these as a formula ("CSV injection").
_FORMULA_PREFIXES: Final = ("=", "+", "-", "@")


class ExportPeriod(StrEnum):
    THIS_MONTH = "tm"
    LAST_MONTH = "lm"
    THIS_YEAR = "ty"
    ALL = "all"


def export_range(
    period: ExportPeriod, now_local: datetime
) -> tuple[datetime | None, datetime | None]:
    """[start, end) of local midnights in `now_local`'s time zone; (None, None) = everything."""
    tz = now_local.tzinfo
    if tz is None:
        raise ValueError("now_local must be timezone-aware")
    today = now_local.date()

    def midnight(day: date) -> datetime:
        return datetime(day.year, day.month, day.day, tzinfo=tz)

    if period is ExportPeriod.THIS_MONTH:
        return midnight(month_start(today)), midnight(next_month_start(today))
    if period is ExportPeriod.LAST_MONTH:
        this_month = month_start(today)
        return midnight(month_start(this_month - timedelta(days=1))), midnight(this_month)
    if period is ExportPeriod.THIS_YEAR:
        return midnight(date(today.year, 1, 1)), midnight(date(today.year + 1, 1, 1))
    return None, None


def safe_cell(value: str | None) -> str:
    """Text cell that a spreadsheet will not evaluate (a leading `'` disarms formulas)."""
    if not value:
        return ""
    # Spreadsheets skip leading whitespace, so " =1+1" is checked like "=1+1".
    starts_formula = value.lstrip().startswith(_FORMULA_PREFIXES) or value[0] in "\t\r\n"
    return "'" + value if starts_formula else value
