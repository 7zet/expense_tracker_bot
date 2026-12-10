import pytest
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.integration


async def test_postgres_is_reachable(db_session: AsyncSession) -> None:
    version = await db_session.scalar(text("SHOW server_version"))
    assert version is not None
    assert version.startswith("16")


async def test_redis_roundtrip(redis: Redis) -> None:
    await redis.set("expense_tracker:test", "ok", ex=10)
    assert await redis.get("expense_tracker:test") == "ok"
