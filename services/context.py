"""Har bir servis chaqiruvining konteksti: kim, qaysi bazada, qaysi vaqtda."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from db.database import Database


def utc_iso(moment: datetime) -> str:
    """Bir xil uzunlikdagi UTC matn, shuning uchun SQL'da solishtirish mumkin."""
    if moment.tzinfo is None:
        raise ValueError("Vaqt zonasi ko'rsatilmagan")
    return moment.astimezone(UTC).isoformat(timespec="microseconds")


@dataclass(frozen=True)
class Ctx:
    db: Database
    user_id: int
    tz: ZoneInfo
    now: datetime

    @property
    def today(self) -> date:
        return self.now.astimezone(self.tz).date()

    @property
    def stamp(self) -> str:
        return utc_iso(self.now)
