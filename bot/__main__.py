"""Botni ishga tushirish: uv run python -m bot"""

import asyncio
import logging
import sys
from datetime import datetime

from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramUnauthorizedError
from aiogram.types import BotCommand, MenuButtonWebApp, WebAppInfo

from agent.loop import Agent
from agent.speech import make_transcriber
from bot.alerts import owner_alerts
from bot.handlers import APP_COMMAND, COMMANDS, build_router
from bot.middleware import UserMiddleware
from config import load_config, setup_logging
from db.database import Database
from db.migrate import migrate
from llm.factory import KEYS, open_provider

log = logging.getLogger("bot")


async def main() -> None:
    config = load_config()
    missing = [
        name
        for name, value in (
            ("TELEGRAM_TOKEN", config.telegram_token),
            (KEYS[config.llm_provider], config.llm_key),
            ("LLM_MODEL", config.llm_model),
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

    version = await asyncio.to_thread(migrate, config.database_url, config.backup_dir, datetime.now())
    log.info("baza versiyasi: %s, AI: %s %s", version, config.llm_provider, config.llm_model)

    async with (
        Database(config.database_url) as db,
        open_provider(config.llm_provider, config.llm_model, config.llm_key) as llm,
        Bot(config.telegram_token) as bot,
        owner_alerts(bot, config.owner_id, "bot"),
    ):
        dispatcher = Dispatcher(
            agent=Agent(llm), transcriber=transcriber, config=config,
            webapp_url=config.webapp_url,
        )
        dispatcher.include_router(
            build_router(UserMiddleware(db, config.default_tz, config.allowed_users))
        )
        commands = {**(APP_COMMAND if config.webapp_url else {}), **COMMANDS}
        try:
            await bot.set_my_commands([BotCommand(command=c, description=d) for c, d in commands.items()])
            if config.webapp_url:
                await bot.set_chat_menu_button(
                    menu_button=MenuButtonWebApp(text="📱 Ilova", web_app=WebAppInfo(url=config.webapp_url + "/"))
                )
        except TelegramUnauthorizedError:
            sys.exit("TELEGRAM_TOKEN noto'g'ri. @BotFather bergan tokenni .env faylga qayta kiriting")
        # Avtomatik xabarlarni alohida jarayon yuboradi: python -m scheduler
        await dispatcher.start_polling(bot, allowed_updates=dispatcher.resolve_used_update_types())


if __name__ == "__main__":
    setup_logging()
    asyncio.run(main())
