"""Shared arq helpers."""

from __future__ import annotations

from arq.connections import RedisSettings

from app.config import APP_NAME, Settings

JOBS_QUEUE = f"{APP_NAME}:jobs"
STT_QUEUE = f"{APP_NAME}:stt"


def redis_settings(settings: Settings) -> RedisSettings:
    return RedisSettings.from_dsn(settings.redis_url)
