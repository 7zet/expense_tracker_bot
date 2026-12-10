import pytest
from redis.asyncio import Redis

from app.ai.rate_limit import Limit, RateLimiter

pytestmark = pytest.mark.integration


async def test_fixed_windows(redis: Redis) -> None:
    now = [1_000_000.0]
    limiter = RateLimiter(redis, [Limit(3, 60), Limit(5, 3600)], clock=lambda: now[0])

    assert [await limiter.hit(1) for _ in range(4)] == [True, True, True, False]
    assert await limiter.hit(2) is True  # per user

    now[0] += 60  # next minute window: allowed again until the hourly limit (5/hour)
    assert await limiter.hit(1) is True  # 5th call this hour (the refused one counted too)
    assert await limiter.hit(1) is False
    keys = await redis.keys("expense_tracker:rl:llm:1:*")
    assert len(keys) == 3
    ttls = [await redis.ttl(k) for k in keys]
    assert all(0 < ttl <= 3605 for ttl in ttls)


async def test_hourly_limit(redis: Redis) -> None:
    now = [2_000_000.0]
    limiter = RateLimiter(redis, [Limit(100, 60), Limit(2, 3600)], clock=lambda: now[0])
    assert await limiter.hit(7)
    assert await limiter.hit(7)
    assert not await limiter.hit(7)
