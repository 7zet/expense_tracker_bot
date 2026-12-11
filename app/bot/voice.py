"""What the bot needs to hand voice messages to the STT worker (injected as `voice_input`)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from redis.asyncio import Redis

from app.ai.rate_limit import Limit, RateLimiter
from app.config import Settings
from app.stt.status import SttStatusStore


class JobQueue(Protocol):
    """The part of `arq.ArqRedis` we use."""

    async def enqueue_job(self, function: str, *args: Any, **kwargs: Any) -> Any: ...


@dataclass(frozen=True, slots=True)
class VoiceInput:
    queue: JobQueue
    status: SttStatusStore
    limiter: RateLimiter | None = None
    redis: Any = None  # for the queue length in /stt_status (optional)


def voice_rate_limiter(settings: Settings, redis: Redis) -> RateLimiter:
    """Voice messages per user — separate from the LLM limit (scope `stt`)."""
    return RateLimiter(
        redis,
        [
            Limit(settings.stt_rate_limit_per_minute, 60),
            Limit(settings.stt_rate_limit_per_day, 24 * 3600),
        ],
        scope="stt",
    )
