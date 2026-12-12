"""General background jobs worker (FX, recurring, cleanup...).

Run: `arq app.workers.jobs.WorkerSettings`

Cron schedules are evaluated in Asia/Tashkent (`WorkerSettings.timezone`), the CBU's time zone:
containers run in UTC, and arq would otherwise use the system time zone.
"""

from __future__ import annotations

from typing import Any, ClassVar, Final

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.i18n import I18n
from arq import cron

from app.bot.cards import trip_summary_text
from app.bot.delivery import BotTarget, deliver_draft_cards
from app.bot.i18n import create_i18n
from app.bot.notify import send_localized
from app.config import get_settings
from app.db import create_engine, create_session_factory
from app.domain.fx import CBU_TIMEZONE
from app.logging import get_logger, setup_logging
from app.models import User
from app.repositories import UserRepository
from app.services import (
    DraftService,
    RecurringService,
    TransactionService,
    TripService,
    TripSummary,
)
from app.services.drafts import user_tz
from app.services.errors import ServiceError
from app.services.fx import FetchFailureTracker, FxContext, FxFetchError
from app.services.recurring import DueDraft
from app.workers.common import (
    JOBS_QUEUE,
    SHUTDOWN_WAIT_SEC,
    close_worker_resources,
    create_fx_context,
    redis_settings,
)

log = get_logger(__name__)

# Trips end at local midnight after their last day; checking every 15 minutes is plenty.
TRIP_CHECK_MINUTES: Final = frozenset({1, 16, 31, 46})

# Rules are due at 09:00 in their own time zone (most zones are whole, half or quarter hours).
RECURRING_CHECK_MINUTES: Final = frozenset({1, 16, 31, 46})

# 00:05, 09:05, 13:05, 18:05 Asia/Tashkent (CLAUDE.md §2.5).
FX_FETCH_HOURS: Final = frozenset({0, 9, 13, 18})
FX_FETCH_MINUTE: Final = 5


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


async def send_trip_summary(ctx: dict[str, Any], summary: TripSummary) -> int:
    bot: Bot | None = ctx.get("bot")
    if bot is None:
        log.warning("jobs.trip_summary_skipped", reason="no BOT_TOKEN", space_id=summary.space.id)
        return 0

    def render(user: User) -> tuple[str, InlineKeyboardMarkup | None]:
        return trip_summary_text(summary, user.language, user_tz(user)), None

    return await send_localized(bot, ctx["i18n"], summary.members, render)


async def archive_finished_trips(ctx: dict[str, Any]) -> dict[str, int]:
    """Archive trips whose end date has passed and send each member a summary. Idempotent:
    a trip is claimed by one run only, and the summary goes out after the commit."""
    async with ctx["session_factory"]() as session:
        summaries = await TripService(session).archive_finished()
        await session.commit()
    delivered = 0
    for summary in summaries:
        delivered += await send_trip_summary(ctx, summary)
    log.info("jobs.trips_archived", trips=len(summaries), delivered=delivered)
    return {"archived": len(summaries), "delivered": delivered}


async def send_due_draft(ctx: dict[str, Any], bot: Bot, due: DueDraft) -> bool:
    """The confirmation card of a recurring draft, in the creator's language. Best effort: an
    undelivered draft just expires like any other."""
    i18n: I18n = ctx["i18n"]
    fx: FxContext = ctx["fx"]
    async with ctx["session_factory"]() as session:
        user = await UserRepository(session).get(due.user.id)
        if user is None:
            return False
        try:
            view = await DraftService(session, fx=fx.service(session)).get_pending_view(
                user, due.draft_id
            )
            with i18n.context(), i18n.use_locale(user.language.value):
                await deliver_draft_cards(BotTarget(bot, user.tg_id), [view], user, session, fx)
        except (TelegramAPIError, ServiceError) as exc:
            log.info("jobs.recurring_card_failed", rule_id=due.rule_id, error=type(exc).__name__)
            return False
        await session.commit()
    return True


async def create_recurring_drafts(ctx: dict[str, Any]) -> dict[str, int]:
    """Turn due recurring rules into drafts and send their cards. Idempotent: a rule moves to
    its next date in the transaction that creates the draft; cards go out after the commit."""
    bot: Bot | None = ctx.get("bot")
    if bot is None:
        # A draft nobody can see would silently expire: leave the rules due.
        log.warning("jobs.recurring_skipped", reason="no BOT_TOKEN")
        return {"drafts": 0, "delivered": 0}
    drafts = delivered = 0
    async with ctx["session_factory"]() as session:
        created = await RecurringService(session).run_due()
        await session.commit()
    for due in created:
        drafts += 1
        try:
            delivered += await send_due_draft(ctx, bot, due)
        except Exception as exc:  # the other cards still have to go out
            log.exception("jobs.recurring_card_error", rule_id=due.rule_id, error=str(exc))
    if drafts:
        log.info("jobs.recurring_drafts", drafts=drafts, delivered=delivered)
    return {"drafts": drafts, "delivered": delivered}


async def notify_admin(ctx: dict[str, Any], text: str) -> bool:
    """Plain-text operational message to ADMIN_TG_ID (English, not user-facing UI)."""
    bot: Bot | None = ctx.get("bot")
    admin_id: int | None = ctx.get("admin_tg_id")
    if bot is None or admin_id is None:
        log.warning("jobs.admin_alert_skipped", reason="no BOT_TOKEN or ADMIN_TG_ID", text=text)
        return False
    try:
        await bot.send_message(admin_id, text, parse_mode=None)
    except TelegramAPIError as exc:
        log.error("jobs.admin_alert_failed", error=str(exc))
        return False
    return True


async def backfill_fx_rates(ctx: dict[str, Any]) -> dict[str, int]:
    """Convert records saved while their rate was pending (or stale). Idempotent."""
    async with ctx["session_factory"]() as session:
        fx = ctx["fx"].service(session)
        result = await TransactionService(session, fx=fx).backfill_fx()
        await session.commit()
    log.info(
        "jobs.fx_backfill",
        filled=result.filled,
        refreshed=result.refreshed,
        remaining=result.remaining,
    )
    return {"filled": result.filled, "refreshed": result.refreshed, "remaining": result.remaining}


async def fetch_fx_rates(ctx: dict[str, Any]) -> dict[str, Any]:
    """Fetch the latest rates (CBU, Frankfurter fallback), upsert them, then backfill.

    Alerting: after FX_ALERT_AFTER_FAILURES consecutive failed runs the admin gets one message
    (not one per run); the next successful run sends a single "recovered" note.
    """
    tracker: FetchFailureTracker = ctx["fx_failures"]
    async with ctx["session_factory"]() as session:
        try:
            result = await ctx["fx"].service(session).fetch_and_store()
        except FxFetchError as exc:
            await session.rollback()
            failures, alert = await tracker.record_failure()
            log.error("jobs.fx_fetch_failed", failures=failures, error=str(exc))
            if alert:
                await notify_admin(
                    ctx,
                    f"⚠️ FX rates: {failures} scheduled fetches in a row failed "
                    f"(CBU and Frankfurter). Records keep the last known rate, marked stale.\n"
                    f"Last error: {exc}",
                )
            return {"ok": False, "failures": failures}
        await session.commit()
    if await tracker.record_success():
        await notify_admin(ctx, f"✅ FX rates are fetched again (source: {result.source}).")
    log.info(
        "jobs.fx_fetched",
        source=result.source,
        rate_date=result.rate_date.isoformat(),
        count=result.count,
        fallback_errors=list(result.errors),
    )
    backfill = await backfill_fx_rates(ctx)
    return {
        "ok": True,
        "source": result.source.value,
        "rate_date": result.rate_date.isoformat(),
        "count": result.count,
        **backfill,
    }


async def on_startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    setup_logging(settings.log_level, json=settings.is_prod)
    ctx["engine"] = create_engine(settings)
    ctx["session_factory"] = create_session_factory(ctx["engine"])
    ctx["fx"], ctx["http"] = create_fx_context(settings, ctx["redis"])
    ctx["fx_failures"] = FetchFailureTracker(ctx["redis"], settings.fx_alert_after_failures)
    token = settings.bot_token.get_secret_value()
    ctx["bot"] = (
        Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML)) if token else None
    )
    ctx["admin_tg_id"] = settings.admin_tg_id
    ctx["i18n"] = create_i18n()
    log.info(
        "worker_jobs.started",
        crons=[c.name for c in WorkerSettings.cron_jobs],
        timezone=str(WorkerSettings.timezone),
    )


async def on_shutdown(ctx: dict[str, Any]) -> None:
    await close_worker_resources(ctx)
    log.info("worker_jobs.stopped")


class WorkerSettings:
    functions: ClassVar[list[Any]] = [
        heartbeat,
        cleanup_expired_drafts,
        fetch_fx_rates,
        backfill_fx_rates,
        archive_finished_trips,
        create_recurring_drafts,
    ]
    cron_jobs: ClassVar[list[Any]] = [
        cron(cleanup_expired_drafts, minute=7, run_at_startup=True, unique=True),
        cron(
            archive_finished_trips,
            minute=set(TRIP_CHECK_MINUTES),
            run_at_startup=True,
            unique=True,
        ),
        cron(
            create_recurring_drafts,
            minute=set(RECURRING_CHECK_MINUTES),
            run_at_startup=True,
            unique=True,
        ),
        # Also at startup, so a fresh deploy has today's rates and backfills right away.
        cron(
            fetch_fx_rates,
            hour=set(FX_FETCH_HOURS),
            minute=FX_FETCH_MINUTE,
            run_at_startup=True,
            unique=True,
        ),
    ]
    queue_name = JOBS_QUEUE
    redis_settings = redis_settings(get_settings())
    timezone = CBU_TIMEZONE
    job_completion_wait = SHUTDOWN_WAIT_SEC  # SIGTERM: let running jobs finish first
    on_startup = on_startup
    on_shutdown = on_shutdown
