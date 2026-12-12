"""Bot entrypoint: `python -m app.bot.main` (long polling)."""

from __future__ import annotations

import asyncio
from typing import Final

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.storage.base import BaseStorage
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.utils.i18n import I18n
from arq.connections import create_pool
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.factory import create_ai_parser
from app.ai.parser import AIParser
from app.bank_parsers import BankParserRegistry, default_registry
from app.bot.commands import set_bot_commands, set_menu_button
from app.bot.errors import ErrorReporter, IgnoreStaleCallbackAnswers, on_error
from app.bot.forward_batch import ForwardBatcher, ForwardDelivery
from app.bot.i18n import create_i18n
from app.bot.middlewares import (
    DbSessionMiddleware,
    PrivateChatMiddleware,
    ThrottleMiddleware,
    UserLocaleMiddleware,
    UserMiddleware,
)
from app.bot.routers import build_root_router
from app.bot.voice import VoiceInput, voice_rate_limiter
from app.config import get_settings
from app.db import create_engine, create_session_factory
from app.logging import get_logger, setup_logging
from app.services.fx import FxCache, FxContext, create_http_client, default_sources
from app.shutdown import close_all
from app.stt.status import SttStatusStore
from app.workers.common import STT_QUEUE, redis_settings

log = get_logger(__name__)

# Together with closing resources this stays below the container's stop_grace_period.
UPDATES_SHUTDOWN_TIMEOUT_SEC: Final = 10.0


def create_dispatcher(
    storage: BaseStorage,
    session_factory: async_sessionmaker[AsyncSession],
    i18n: I18n | None = None,
    ai_parser: AIParser | None = None,
    fx: FxContext | None = None,
    voice_input: VoiceInput | None = None,
    forward_batcher: ForwardBatcher | None = None,
    bank_parsers: BankParserRegistry | None = None,
    redis: Redis | None = None,
    error_reporter: ErrorReporter | None = None,
) -> Dispatcher:
    # Everything passed to Dispatcher() besides the storage is injected into handlers as keyword
    # arguments (workflow data).
    dp = Dispatcher(
        storage=storage,
        ai_parser=ai_parser or AIParser(None, None),
        fx=fx,
        voice_input=voice_input,
        forward_batcher=forward_batcher,
        bank_parsers=bank_parsers or default_registry(),
        redis=redis,
        error_reporter=error_reporter,
    )
    i18n = i18n or create_i18n()
    # Order matters: cheap guards first, then session → user (needs session) → locale (needs user).
    dp.update.outer_middleware(PrivateChatMiddleware())
    if redis is not None:
        per_minute = get_settings().bot_rate_limit_per_minute
        dp.update.outer_middleware(ThrottleMiddleware(redis, per_minute, i18n))
    dp.update.outer_middleware(DbSessionMiddleware(session_factory))
    dp.update.outer_middleware(UserMiddleware())
    dp.update.outer_middleware(UserLocaleMiddleware(i18n))
    dp.errors.register(on_error)
    dp.include_router(build_root_router())
    return dp


async def setup_menu_button(bot: Bot, i18n: I18n, webapp_url: str) -> None:
    """Mini App menu button; never fatal (the bot works without the dashboard)."""
    try:
        if await set_menu_button(bot, i18n, webapp_url):
            log.info("bot.menu_button_set", url=webapp_url)
        else:
            log.warning(
                "bot.webapp_not_configured",
                reason="WEBAPP_URL must be a public https:// URL (not localhost / a LAN address)",
                hint="see README 'Mini App' for a tunnel or a domain with Caddy auto-HTTPS",
            )
    except TelegramAPIError as exc:
        log.warning("bot.menu_button_failed", error=str(exc), url=webapp_url)


async def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level, json=settings.is_prod)

    token = settings.bot_token.get_secret_value()
    if not token:
        raise SystemExit("BOT_TOKEN is not set")

    engine = create_engine(settings)
    storage = RedisStorage.from_url(settings.redis_url)
    bot = Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    bot.session.middleware(IgnoreStaleCallbackAnswers())
    redis = Redis.from_url(settings.redis_url)
    i18n = create_i18n()
    ai_parser = create_ai_parser(settings, redis)
    http = create_http_client(settings.fx_http_timeout_sec)
    fx = FxContext(
        sources=default_sources(http, settings.cbu_rates_url, settings.frankfurter_rates_url),
        cache=FxCache(redis),
    )
    # arq pool: enqueues voice jobs on the STT queue and reads the worker's status.
    stt_pool = await create_pool(redis_settings(settings), default_queue_name=STT_QUEUE)
    voice_input = VoiceInput(
        queue=stt_pool,
        status=SttStatusStore(stt_pool),
        limiter=voice_rate_limiter(settings, redis),
        redis=stt_pool,
    )
    session_factory = create_session_factory(engine)
    # Bursts of forwarded notifications → one summary card (0 = cards right away).
    forward_batcher = (
        ForwardBatcher(
            redis,
            window_sec=settings.forward_batch_window_sec,
            deliver=ForwardDelivery(bot, session_factory, i18n, fx),
        )
        if settings.forward_batch_window_sec > 0
        else None
    )
    dp = create_dispatcher(
        storage,
        session_factory,
        i18n,
        ai_parser,
        fx,
        voice_input,
        forward_batcher,
        redis=redis,
        error_reporter=ErrorReporter(settings.admin_tg_id, redis),
    )

    log.info("bot.starting", env=settings.app_env.value, locales=list(i18n.available_locales))
    if ai_parser.provider is None:
        log.warning(
            "bot.llm_disabled",
            reason="AI_FEATURES_ENABLED=false"
            if not settings.ai_features_enabled
            else "GEMINI_API_KEY is empty",
            hint="simple '<what> <amount>' messages still work (fast path)",
        )
    else:
        log.info("bot.llm_enabled", provider=ai_parser.provider.name, model=settings.gemini_model)
    try:
        await bot.delete_webhook(drop_pending_updates=False)
        languages = await set_bot_commands(bot, i18n)
        log.info("bot.commands_registered", languages=[code or "default" for code in languages])
        await setup_menu_button(bot, i18n, settings.webapp_url)
        # SIGTERM / SIGINT: stop polling, let running updates finish, then close everything below.
        await dp.start_polling(
            bot,
            allowed_updates=dp.resolve_used_update_types(),
            tasks_shutdown_timeout=UPDATES_SHUTDOWN_TIMEOUT_SEC,
            close_bot_session=False,
        )
    finally:
        await close_all(
            # Delivers the cards of a burst that is still collecting (needs all the rest).
            ("forward_batcher", forward_batcher.drain if forward_batcher is not None else None),
            ("fsm_storage", storage.close),
            ("stt_pool", stt_pool.aclose),
            ("http", http.aclose),
            ("redis", redis.aclose),
            ("bot_session", bot.session.close),
            ("database", engine.dispose),
        )
        log.info("bot.stopped")


if __name__ == "__main__":
    asyncio.run(main())
