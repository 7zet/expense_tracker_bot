"""Ulanish, tranzaksiya va migratsiyalar."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite

MIGRATIONS = Path(__file__).parent / "migrations"


class Database:
    """Har bir ish birligi o'z ulanishini ochadi, shunda parallel
    foydalanuvchilarning tranzaksiyalari bir-biriga aralashmaydi."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    @asynccontextmanager
    async def read(self) -> AsyncIterator[aiosqlite.Connection]:
        async with aiosqlite.connect(self.path, isolation_level=None) as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute("PRAGMA foreign_keys = ON")
            await conn.execute("PRAGMA busy_timeout = 5000")
            yield conn

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[aiosqlite.Connection]:
        async with self.read() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                await conn.rollback()
                raise
            await conn.commit()

    async def migrate(self) -> int:
        """Yangi migratsiyalarni qo'llaydi, yakuniy versiyani qaytaradi."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        async with self.read() as conn:
            await conn.execute("PRAGMA journal_mode = WAL")
            await conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY)"
            )
            cursor = await conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_version")
            current = (await cursor.fetchone())[0]
            for file in sorted(MIGRATIONS.glob("*.sql")):
                version = int(file.name.split("_")[0])
                if version <= current:
                    continue
                try:
                    await conn.executescript(
                        f"BEGIN;\n{file.read_text(encoding='utf-8')}\n"
                        f"INSERT INTO schema_version VALUES ({version});\nCOMMIT;"
                    )
                except BaseException:
                    if conn.in_transaction:
                        await conn.rollback()
                    raise
                current = version
            return current
