"""General background jobs worker (FX, recurring, cleanup...).

Run: `arq app.workers.jobs.WorkerSettings`
"""

from __future__ import annotations

from typing import Any, ClassVar

from app.config import get_settings
from app.logging import get_logger, setup_logging
from app.workers.common import JOBS_QUEUE, redis_settings

log = get_logger(__name__)


async def heartbeat(ctx: dict[str, Any], note: str = "ping") -> str:
    """Dummy task — proves the queue works end to end."""
    log.info("jobs.heartbeat", note=note, job_id=ctx.get("job_id"))
    return f"pong:{note}"


async def on_startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    setup_logging(settings.log_level, json=settings.is_prod)
    log.info("worker_jobs.started")


async def on_shutdown(ctx: dict[str, Any]) -> None:
    log.info("worker_jobs.stopped")


class WorkerSettings:
    functions: ClassVar[list[Any]] = [heartbeat]
    queue_name = JOBS_QUEUE
    redis_settings = redis_settings(get_settings())
    on_startup = on_startup
    on_shutdown = on_shutdown
