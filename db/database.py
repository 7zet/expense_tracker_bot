"""Ulanishlar va tranzaksiyalar (PostgreSQL)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Self

from psycopg import AsyncConnection
from psycopg.errors import IntegrityError
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

__all__ = ["Connection", "Database", "IntegrityError"]

type Connection = AsyncConnection[dict[str, Any]]


class Database:
    """Har bir ish birligi puldan o'z ulanishini oladi, shunda parallel
    foydalanuvchilarning tranzaksiyalari bir-biriga aralashmaydi."""

    def __init__(self, url: str):
        self.url = url
        self._pool = AsyncConnectionPool(
            url,
            min_size=1,
            max_size=10,
            open=False,
            check=AsyncConnectionPool.check_connection,  # Postgres qayta yonsa, uzilgan ulanish berilmaydi
            kwargs={"autocommit": True, "row_factory": dict_row},
        )

    async def __aenter__(self) -> Self:
        await self._pool.open(wait=True)
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._pool.close()

    @asynccontextmanager
    async def read(self) -> AsyncIterator[Connection]:
        async with self._pool.connection() as conn:
            yield conn

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[Connection]:
        async with self._pool.connection() as conn, conn.transaction():
            yield conn
