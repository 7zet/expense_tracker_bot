"""Botni ishga tushirish: uv run python -m bot"""

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramUnauthorizedError
from aiogram.types import BotCommand

from agent.loop import Agent, make_client
from agent.speech import make_transcriber
from bot.handlers import COMMANDS, build_router
from bot.middleware import UserMiddleware
from config import load_config
from db.database import Database
from scheduler.notifier import Notifier, start_scheduler

log = logging.getLogger("bot")


async def main() -> None:
    config = load_config()
    missing = [
        name
        for name, value in (
            ("TELEGRAM_TOKEN", config.telegram_token),
            ("ANTHROPIC_API_KEY", config.anthropic_api_key),
        )
        if not value
    ]
    if missing:
        sys.exit(f".env faylda to'ldirilmagan: {', '.join(missing)}")
    if not config.allowed_users:
        log.warning("ALLOWED_USERS bo'sh: botdan hamma foydalana oladi, API xarajati sizdan ketadi")

    transcriber = make_transcriber(config.openai_api_key, config.transcribe_model)
    if transcriber is None:
        log.warning("OPENAI_API_KEY yo'q yoki noto'g'ri: ovozli xabarlar ishlamaydi, matn va rasm ishlaydi")

    db = Database(config.db_path)
    log.info("baza versiyasi: %s", await db.migrate())

    async with make_client(config.anthropic_api_key) as client, Bot(config.telegram_token) as bot:
        dispatcher = Dispatcher(agent=Agent(client, config.claude_model), transcriber=transcriber)
        dispatcher.include_router(
            build_router(UserMiddleware(db, config.default_tz, config.allowed_users))
        )
        try:
            await bot.set_my_commands([BotCommand(command=c, description=d) for c, d in COMMANDS.items()])
        except TelegramUnauthorizedError:
            sys.exit("TELEGRAM_TOKEN noto'g'ri. @BotFather bergan tokenni .env faylga qayta kiriting")
        scheduler = start_scheduler(Notifier(db, bot, config.allowed_users))
        try:
            await dispatcher.start_polling(bot, allowed_updates=dispatcher.resolve_used_update_types())
        finally:
            scheduler.shutdown(wait=False)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpx2", "aiogram.event", "apscheduler"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    asyncio.run(main())
