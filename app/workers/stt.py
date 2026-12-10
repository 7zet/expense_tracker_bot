"""Speech-to-text worker. Runs in its own container with the `stt` dependency group.

Run: `arq app.workers.stt.WorkerSettings`
Real models and the `transcribe` task arrive in Phase 6.
"""

from __future__ import annotations

from typing import Any, ClassVar

from app.config import get_settings
from app.logging import get_logger, setup_logging
from app.workers.common import STT_QUEUE, redis_settings

log = get_logger(__name__)


async def stt_heartbeat(ctx: dict[str, Any]) -> str:
    """Dummy task until Phase 6."""
    return "stt:pong"


async def on_startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    setup_logging(settings.log_level, json=settings.is_prod)
    log.info("worker_stt.started", models_dir=settings.stt_models_dir)


class WorkerSettings:
    functions: ClassVar[list[Any]] = [stt_heartbeat]
    queue_name = STT_QUEUE
    redis_settings = redis_settings(get_settings())
    max_jobs = get_settings().stt_max_jobs
    on_startup = on_startup
