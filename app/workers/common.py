"""Shared arq helpers."""

from __future__ import annotations

from arq.connections import RedisSettings

from app.config import APP_SLUG, Settings

JOBS_QUEUE = f"{APP_SLUG}:jobs"
STT_QUEUE = f"{APP_SLUG}:stt"


def redis_settings(settings: Settings) -> RedisSettings:
    return RedisSettings.from_dsn(settings.redis_url)
