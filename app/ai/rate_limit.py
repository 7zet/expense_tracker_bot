"""Per-user rate limits for paid/limited API calls (Redis fixed windows)."""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Final

from redis.asyncio import Redis

from app.config import APP_SLUG

KEY_PREFIX: Final = f"{APP_SLUG}:rl"


@dataclass(frozen=True, slots=True)
class Limit:
    max_calls: int
    window_sec: int


class RateLimiter:
    """`await limiter.hit(user_id)` → True if allowed (and counted), False if over a limit.

    Every window is counted independently (e.g. 6/minute and 200/day); a call is allowed only
    when it fits all of them. A refused call still counts — retry storms don't get through.
    """

    def __init__(
        self,
        redis: Redis,
        limits: Sequence[Limit],
        *,
        scope: str = "llm",
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.redis = redis
        self.limits = tuple(limits)
        self.scope = scope
        self._clock = clock

    def _key(self, user_id: int, limit: Limit, now: float) -> str:
        window = int(now // limit.window_sec)
        return f"{KEY_PREFIX}:{self.scope}:{user_id}:{limit.window_sec}:{window}"

    async def hit(self, user_id: int) -> bool:
        now = self._clock()
        allowed = True
        async with self.redis.pipeline(transaction=True) as pipe:
            for limit in self.limits:
                key = self._key(user_id, limit, now)
                pipe.incr(key)
                pipe.expire(key, limit.window_sec + 5)
            results = await pipe.execute()
        for limit, count in zip(self.limits, results[::2], strict=True):
            if int(count) > limit.max_calls:
                allowed = False
        return allowed
