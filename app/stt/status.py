"""Worker health in Redis, read by the bot (voice availability) and by `/stt_status` (admin).

The worker publishes a snapshot at startup, every `PUBLISH_EVERY_SEC` and after every job. The
key expires after `STATUS_TTL_SEC`, so "no status" means "the STT worker is not running".
"""

from __future__ import annotations

import os
import resource
import socket
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Final

from pydantic import BaseModel, Field, ValidationError

from app.config import APP_SLUG

STATUS_KEY: Final = f"{APP_SLUG}:stt:status"
STATUS_TTL_SEC: Final = 180
PUBLISH_EVERY_SEC: Final = 60


class ModelState(BaseModel):
    role: str
    name: str
    backend: str | None = None
    loaded: bool = False
    lazy: bool = False
    error: str | None = None


class SttStatus(BaseModel):
    host: str = Field(default_factory=socket.gethostname)
    pid: int = Field(default_factory=os.getpid)
    started_at: datetime
    updated_at: datetime
    models: list[ModelState] = Field(default_factory=list)
    local_ready: bool = False
    groq_ready: bool = False
    groq_model: str = ""
    ffmpeg: bool = True
    routes: dict[str, str] = Field(default_factory=dict)
    rss_mb: float | None = None
    max_jobs: int = 1
    jobs_ok: int = 0
    jobs_failed: int = 0
    last_error: str | None = None
    last_error_at: datetime | None = None


def rss_mb() -> float | None:
    """Current resident memory of this process (Linux), else the peak (other platforms)."""
    status = Path("/proc/self/status")
    try:
        for line in status.read_text().splitlines():
            if line.startswith("VmRSS:"):
                return round(int(line.split()[1]) / 1024, 1)  # kB
    except (OSError, ValueError, IndexError):
        pass
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    divisor = 1024 * 1024 if sys.platform == "darwin" else 1024  # bytes on macOS, kB on Linux
    return round(peak / divisor, 1) if peak else None


class SttStatusStore:
    def __init__(self, redis: Any) -> None:
        self.redis = redis

    async def publish(self, status: SttStatus) -> None:
        await self.redis.set(STATUS_KEY, status.model_dump_json(), ex=STATUS_TTL_SEC)

    async def read(self) -> SttStatus | None:
        raw = await self.redis.get(STATUS_KEY)
        if raw is None:
            return None
        try:
            return SttStatus.model_validate_json(raw)
        except ValidationError:
            return None

    async def clear(self) -> None:
        await self.redis.delete(STATUS_KEY)
