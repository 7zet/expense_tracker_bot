"""Har bir servis chaqiruvining konteksti: kim, qaysi bazada, qaysi vaqtda."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from db.database import Connection, Database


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
    source: str = "bot"  # amallar jurnaliga: bot yoki ilova
    off: frozenset[str] = frozenset()  # foydalanuvchi o'chirib qo'ygan modullar
    # Berilsa, shu ctx bilan qilingan o'zgarishlar yig'iladi: "Bekor qilish" tugmasi ularni qaytaradi
    journal: list[dict] | None = None

    def has(self, module: str) -> bool:
        return module not in self.off

    @property
    def today(self) -> date:
        return self.now.astimezone(self.tz).date()

    @property
    def stamp(self) -> str:
        return utc_iso(self.now)

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[Connection]:
        """Bitta foydalanuvchining yozuvlari navbat bilan bajariladi (bot va worker alohida
        jarayon), masalan bitta mijoz ikki marta yaratilib qolmaydi. Boshqalar kutmaydi."""
        async with self.db.transaction() as conn:
            await conn.execute("SELECT pg_advisory_xact_lock(%s::bigint)", (self.user_id,))
            yield conn
