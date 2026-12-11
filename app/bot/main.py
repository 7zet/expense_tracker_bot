"""Bot entrypoint: `python -m app.bot.main` (long polling)."""

from __future__ import annotations

import asyncio

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.base import BaseStorage
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.utils.i18n import I18n
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.factory import create_llm_provider
from app.ai.parser import AIParser
from app.ai.rate_limit import Limit, RateLimiter
from app.bot.commands import set_bot_commands
from app.bot.i18n import create_i18n
from app.bot.middlewares import DbSessionMiddleware, UserLocaleMiddleware, UserMiddleware
from app.bot.routers import build_root_router
from app.config import Settings, get_settings
from app.db import create_engine, create_session_factory
from app.logging import get_logger, setup_logging
from app.services.fx import FxCache, FxContext, create_http_client, default_sources

log = get_logger(__name__)


def create_dispatcher(
    storage: BaseStorage,
    session_factory: async_sessionmaker[AsyncSession],
    i18n: I18n | None = None,
    ai_parser: AIParser | None = None,
    fx: FxContext | None = None,
) -> Dispatcher:
    # `ai_parser` and `fx` are injected into handlers as keyword arguments (workflow data).
    dp = Dispatcher(storage=storage, ai_parser=ai_parser or AIParser(None, None), fx=fx)
    # Order matters: session → user (needs session) → locale (needs user).
    dp.update.outer_middleware(DbSessionMiddleware(session_factory))
    dp.update.outer_middleware(UserMiddleware())
    dp.update.outer_middleware(UserLocaleMiddleware(i18n or create_i18n()))
    dp.include_router(build_root_router())
    return dp


def create_ai_parser(settings: Settings, redis: Redis) -> AIParser:
    """LLM provider (None without a key / with AI disabled) + per-user Redis rate limit."""
    limiter = RateLimiter(
        redis,
        [
            Limit(settings.llm_rate_limit_per_minute, 60),
            Limit(settings.llm_rate_limit_per_day, 24 * 3600),
        ],
    )
    return AIParser(create_llm_provider(settings), limiter)


async def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level, json=settings.is_prod)

    token = settings.bot_token.get_secret_value()
    if not token:
        raise SystemExit("BOT_TOKEN is not set")

    engine = create_engine(settings)
    storage = RedisStorage.from_url(settings.redis_url)
    bot = Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    redis = Redis.from_url(settings.redis_url)
    i18n = create_i18n()
    ai_parser = create_ai_parser(settings, redis)
    http = create_http_client(settings.fx_http_timeout_sec)
    fx = FxContext(
        sources=default_sources(http, settings.cbu_rates_url, settings.frankfurter_rates_url),
        cache=FxCache(redis),
    )
    dp = create_dispatcher(storage, create_session_factory(engine), i18n, ai_parser, fx)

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
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await storage.close()
        await http.aclose()
        await redis.aclose()
        await bot.session.close()
        await engine.dispose()
        log.info("bot.stopped")


if __name__ == "__main__":
    asyncio.run(main())
