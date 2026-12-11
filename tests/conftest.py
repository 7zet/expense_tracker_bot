"""Shared fixtures.

Integration tests use a real Postgres + Redis (see `make services`, or the service containers
in CI). When they are unreachable the tests are skipped locally, but fail when
REQUIRE_SERVICES=1 (CI), so a broken CI setup never passes silently.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterator

import pytest
from aiogram.utils.i18n import I18n
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession, create_async_engine

from app.bot.i18n import create_i18n
from app.models import Base

TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://expense_tracker:expense_tracker@localhost:55432/expense_tracker_test",
)
TEST_REDIS_URL = os.getenv("TEST_REDIS_URL", "redis://localhost:56379/15")
REQUIRE_SERVICES = os.getenv("REQUIRE_SERVICES") == "1"


def _unavailable(what: str, exc: BaseException) -> None:
    msg = f"{what} is not available ({exc!r}); run `make services`"
    if REQUIRE_SERVICES:
        pytest.fail(msg)
    pytest.skip(msg)


async def _ensure_database(url: str) -> None:
    """Create the test database if it does not exist yet."""
    target = make_url(url)
    admin = create_async_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as conn:
            exists = await conn.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": target.database}
            )
            if not exists:
                await conn.execute(text(f'CREATE DATABASE "{target.database}"'))
    finally:
        await admin.dispose()


_schema_fresh = False


@pytest.fixture
async def db_engine() -> AsyncIterator[AsyncEngine]:
    global _schema_fresh
    try:
        await _ensure_database(TEST_DATABASE_URL)
    except Exception as exc:  # any connect/auth failure means "not available"
        _unavailable("Postgres", exc)
    engine = create_async_engine(TEST_DATABASE_URL)
    async with engine.begin() as conn:
        if not _schema_fresh:
            # Once per test run: rebuild the schema, so new columns of a long-lived local test
            # DB are never missing (`create_all` does not alter existing tables).
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
            _schema_fresh = True
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest.fixture
async def db_session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """A session inside an outer transaction that is always rolled back.

    Code under test may call `commit()` — it only releases a SAVEPOINT.
    """
    conn: AsyncConnection = await db_engine.connect()
    outer = await conn.begin()
    session = AsyncSession(
        bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )
    try:
        yield session
    finally:
        await session.close()
        await outer.rollback()
        await conn.close()


@pytest.fixture
async def redis() -> AsyncIterator[Redis]:
    client: Redis = Redis.from_url(TEST_REDIS_URL, decode_responses=True)
    try:
        await client.ping()
    except (OSError, RedisError) as exc:
        await client.aclose()
        _unavailable("Redis", exc)
    await client.flushdb()
    yield client
    await client.flushdb()
    await client.aclose()


@pytest.fixture(scope="session")
def i18n() -> I18n:
    """Catalogs are compiled from .po in memory (app/bot/i18n.py) — no .mo build step needed."""
    return create_i18n()


@pytest.fixture(params=["uz", "en"])
def locale(request: pytest.FixtureRequest, i18n: I18n) -> Iterator[str]:
    """Run the test once per locale with an active i18n context."""
    code: str = request.param
    with i18n.context(), i18n.use_locale(code):
        yield code


@pytest.fixture
def en(i18n: I18n) -> Iterator[I18n]:
    with i18n.context(), i18n.use_locale("en"):
        yield i18n
