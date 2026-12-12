"""Per-user Redis keys outside the FSM storage (rate-limit windows, forward batches)."""

from __future__ import annotations

from typing import Any

from redis.exceptions import RedisError

from app.ai.rate_limit import KEY_PREFIX as RATE_LIMIT_PREFIX
from app.bot.forward_batch import KEY_PREFIX as FORWARD_PREFIX
from app.logging import get_logger

log = get_logger(__name__)


def _belongs_to(key: str | bytes, user_id: int) -> bool:
    """Exact check after the glob: `*` also matches `:`, so for user 60 the pattern would catch
    the 60-second windows of everybody (`rl:<scope>:<user>:<window>:<slot>`)."""
    name = key.decode() if isinstance(key, bytes) else key
    if name.startswith(f"{RATE_LIMIT_PREFIX}:"):
        _scope, owner, *_rest = name.removeprefix(f"{RATE_LIMIT_PREFIX}:").split(":")
        return owner == str(user_id)
    return True


async def clear_user_keys(redis: Any, user_id: int) -> int:
    """Delete them right away (/delete_me). Best effort: they all expire by themselves."""
    deleted = 0
    try:
        for pattern in (f"{RATE_LIMIT_PREFIX}:*:{user_id}:*", f"{FORWARD_PREFIX}:{user_id}:*"):
            keys = [
                key
                async for key in redis.scan_iter(match=pattern, count=500)
                if _belongs_to(key, user_id)
            ]
            if keys:
                deleted += int(await redis.delete(*keys))
    except (RedisError, OSError) as exc:
        log.warning("user_keys.clear_failed", user_id=user_id, error=type(exc).__name__)
    return deleted
