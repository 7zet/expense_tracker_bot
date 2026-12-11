"""Shared arq helpers."""

from __future__ import annotations

from typing import Any

from arq.connections import RedisSettings

from app.config import APP_SLUG, Settings
from app.services.fx import FxCache, FxContext, create_http_client, default_sources

JOBS_QUEUE = f"{APP_SLUG}:jobs"
STT_QUEUE = f"{APP_SLUG}:stt"
# Task names shared by the producer (bot) and the worker.
TRANSCRIBE_JOB = "transcribe"


def redis_settings(settings: Settings) -> RedisSettings:
    return RedisSettings.from_dsn(settings.redis_url)


def create_fx_context(settings: Settings, redis: Any) -> tuple[FxContext, Any]:
    """(FX context, its HTTP client — close it on shutdown)."""
    http = create_http_client(settings.fx_http_timeout_sec)
    sources = default_sources(http, settings.cbu_rates_url, settings.frankfurter_rates_url)
    return FxContext(sources=sources, cache=FxCache(redis)), http
