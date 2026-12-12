"""Shared arq helpers."""

from __future__ import annotations

from typing import Any, Final

from arq.connections import RedisSettings

from app.config import APP_SLUG, Settings
from app.services.fx import FxCache, FxContext, create_http_client, default_sources
from app.shutdown import close_all

JOBS_QUEUE = f"{APP_SLUG}:jobs"
STT_QUEUE = f"{APP_SLUG}:stt"
# On SIGTERM arq waits this long for running jobs before cancelling them (cancelled jobs are
# re-queued). Stays below the containers' stop_grace_period.
SHUTDOWN_WAIT_SEC: Final = 10
# Task names shared by the producer (bot) and the worker.
TRANSCRIBE_JOB = "transcribe"


def redis_settings(settings: Settings) -> RedisSettings:
    return RedisSettings.from_dsn(settings.redis_url)


def create_fx_context(settings: Settings, redis: Any) -> tuple[FxContext, Any]:
    """(FX context, its HTTP client — close it on shutdown)."""
    http = create_http_client(settings.fx_http_timeout_sec)
    sources = default_sources(http, settings.cbu_rates_url, settings.frankfurter_rates_url)
    return FxContext(sources=sources, cache=FxCache(redis)), http


async def close_worker_resources(ctx: dict[str, Any]) -> None:
    """HTTP client, bot session and DB pool; arq closes its own Redis pool afterwards."""
    http, bot, engine = ctx.get("http"), ctx.get("bot"), ctx.get("engine")
    await close_all(
        ("http", http.aclose if http is not None else None),
        ("bot_session", bot.session.close if bot is not None else None),
        ("database", engine.dispose if engine is not None else None),
    )
