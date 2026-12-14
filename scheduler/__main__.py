"""Avtomatik xabarlar jarayoni: python -m scheduler. Bot to'xtab qolsa ham ishlayveradi."""

import asyncio
import logging
import signal
import sys
from datetime import datetime

from aiogram import Bot

from bot.alerts import owner_alerts
from config import load_config, setup_logging
from db.backup import backup
from db.database import Database
from db.migrate import migrate
from scheduler.notifier import Notifier, start_scheduler

log = logging.getLogger("worker")


async def main() -> None:
    config = load_config()
    if not config.telegram_token:
        sys.exit(".env faylda to'ldirilmagan: TELEGRAM_TOKEN")
    await asyncio.to_thread(migrate, config.database_url, config.backup_dir, datetime.now())

    async def daily_backup(now: datetime) -> None:
        file = await asyncio.to_thread(backup, config.database_url, config.backup_dir, now)
        log.info("zaxira nusxa: %s (%d KB)", file.name, file.stat().st_size // 1024)

    stop = asyncio.Event()
    for name in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(name, stop.set)
    async with (
        Database(config.database_url) as db,
        Bot(config.telegram_token) as bot,
        owner_alerts(bot, config.owner_id, "worker"),
    ):
        notifier = Notifier(
            db, bot, config.allowed_users, system={"backup": daily_backup}, webapp_url=config.webapp_url,
        )
        scheduler = start_scheduler(notifier)
        log.info("navbat ishga tushdi")
        await stop.wait()
        scheduler.shutdown(wait=False)


if __name__ == "__main__":
    setup_logging()
    asyncio.run(main())
