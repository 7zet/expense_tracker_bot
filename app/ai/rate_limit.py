"""Per-user rate limits (Redis fixed windows): LLM / STT calls, bot updates, Mini App API."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Final

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.config import APP_SLUG
from app.logging import get_logger

log = get_logger(__name__)

KEY_PREFIX: Final = f"{APP_SLUG}:rl"
# `llm` and `stt` count per `users.id`; these two run before the user is loaded and count per
# Telegram id.
API_SCOPE: Final = "api"
BOT_SCOPE: Final = "bot"
# A general throttle must not take the service down with Redis, nor wait for it.
THROTTLE_TIMEOUT_SEC: Final = 1.0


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

    async def hit_or_open(self, owner_id: int) -> bool:
        """Like :meth:`hit`, but allows the call when Redis is down or slow (fails open).

        For the general throttles only: they protect availability, while authentication and
        permissions never depend on Redis. Paid AI calls use :meth:`hit`.
        """
        try:
            async with asyncio.timeout(THROTTLE_TIMEOUT_SEC):
                return await self.hit(owner_id)
        except (RedisError, OSError, TimeoutError) as exc:
            log.warning("rate_limit.unavailable", scope=self.scope, error=type(exc).__name__)
            return True
