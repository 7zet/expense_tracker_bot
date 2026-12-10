"""General background jobs worker (FX, recurring, cleanup...).

Run: `arq app.workers.jobs.WorkerSettings`
"""

from __future__ import annotations

from typing import Any, ClassVar

from arq import cron

from app.config import get_settings
from app.db import create_engine, create_session_factory
from app.logging import get_logger, setup_logging
from app.services import DraftService
from app.workers.common import JOBS_QUEUE, redis_settings

log = get_logger(__name__)


async def heartbeat(ctx: dict[str, Any], note: str = "ping") -> str:
    """Dummy task — proves the queue works end to end."""
    log.info("jobs.heartbeat", note=note, job_id=ctx.get("job_id"))
    return f"pong:{note}"


async def cleanup_expired_drafts(ctx: dict[str, Any]) -> int:
    """Mark pending drafts older than DRAFT_TTL_HOURS (24h) as expired. Runs every hour."""
    async with ctx["session_factory"]() as session:
        expired = await DraftService(session).expire_stale()
        await session.commit()
    log.info("jobs.drafts_expired", count=expired)
    return expired


async def on_startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    setup_logging(settings.log_level, json=settings.is_prod)
    ctx["engine"] = create_engine(settings)
    ctx["session_factory"] = create_session_factory(ctx["engine"])
    log.info("worker_jobs.started", crons=[c.name for c in WorkerSettings.cron_jobs])


async def on_shutdown(ctx: dict[str, Any]) -> None:
    engine = ctx.get("engine")
    if engine is not None:
        await engine.dispose()
    log.info("worker_jobs.stopped")


class WorkerSettings:
    functions: ClassVar[list[Any]] = [heartbeat, cleanup_expired_drafts]
    cron_jobs: ClassVar[list[Any]] = [
        cron(cleanup_expired_drafts, minute=7, run_at_startup=True, unique=True),
    ]
    queue_name = JOBS_QUEUE
    redis_settings = redis_settings(get_settings())
    on_startup = on_startup
    on_shutdown = on_shutdown
