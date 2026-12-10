"""Bot entrypoint: `python -m app.bot.main` (long polling)."""

from __future__ import annotations

import asyncio

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.base import BaseStorage
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.utils.i18n import I18n
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.commands import set_bot_commands
from app.bot.i18n import create_i18n
from app.bot.middlewares import DbSessionMiddleware, UserLocaleMiddleware, UserMiddleware
from app.bot.routers import build_root_router
from app.config import get_settings
from app.db import create_engine, create_session_factory
from app.logging import get_logger, setup_logging

log = get_logger(__name__)


def create_dispatcher(
    storage: BaseStorage,
    session_factory: async_sessionmaker[AsyncSession],
    i18n: I18n | None = None,
) -> Dispatcher:
    dp = Dispatcher(storage=storage)
    # Order matters: session → user (needs session) → locale (needs user).
    dp.update.outer_middleware(DbSessionMiddleware(session_factory))
    dp.update.outer_middleware(UserMiddleware())
    dp.update.outer_middleware(UserLocaleMiddleware(i18n or create_i18n()))
    dp.include_router(build_root_router())
    return dp


async def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level, json=settings.is_prod)

    token = settings.bot_token.get_secret_value()
    if not token:
        raise SystemExit("BOT_TOKEN is not set")

    engine = create_engine(settings)
    storage = RedisStorage.from_url(settings.redis_url)
    bot = Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    i18n = create_i18n()
    dp = create_dispatcher(storage, create_session_factory(engine), i18n)

    log.info("bot.starting", env=settings.app_env.value, locales=list(i18n.available_locales))
    try:
        await bot.delete_webhook(drop_pending_updates=False)
        languages = await set_bot_commands(bot, i18n)
        log.info("bot.commands_registered", languages=[code or "default" for code in languages])
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await storage.close()
        await bot.session.close()
        await engine.dispose()
        log.info("bot.stopped")


if __name__ == "__main__":
    asyncio.run(main())
