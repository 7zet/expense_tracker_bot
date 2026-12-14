"""Mini App serveri: python -m api"""

import asyncio
import logging
import os
import sys
from datetime import datetime

import uvicorn
from aiogram import Bot

from api.app import create_app
from api.deps import State
from bot.alerts import owner_alerts
from config import load_config, setup_logging
from db.database import Database
from db.migrate import migrate

log = logging.getLogger("api")


async def main() -> None:
    config = load_config()
    if not config.telegram_token:
        sys.exit(".env faylda to'ldirilmagan: TELEGRAM_TOKEN")
    if not config.allowed_users:
        log.warning("ALLOWED_USERS bo'sh: ilovaga hamma kira oladi, har kim faqat o'z ma'lumotini ko'radi")
    await asyncio.to_thread(migrate, config.database_url, config.backup_dir, datetime.now())
    async with (
        Database(config.database_url) as db,
        Bot(config.telegram_token) as bot,
        owner_alerts(bot, config.owner_id, "ilova"),
    ):
        server = uvicorn.Server(uvicorn.Config(
            create_app(State(db, bot, config)),
            host=os.getenv("API_HOST", "127.0.0.1"), port=int(os.getenv("API_PORT") or 8080),
            log_config=None, access_log=False, server_header=False,
            # Konteynerga faqat serverning o'zidagi nginx ulanadi, mijoz IP'si uning sarlavhasidan olinadi
            proxy_headers=True, forwarded_allow_ips=os.getenv("FORWARDED_ALLOW_IPS", "127.0.0.1"),
        ))
        log.info("ilova serveri ishga tushdi")
        await server.serve()


if __name__ == "__main__":
    setup_logging()
    asyncio.run(main())
