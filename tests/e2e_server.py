"""Ilovaning brauzer testlari uchun server (webapp/playwright.config.ts ishga tushiradi).
Vaqtinchalik Postgres, namunaviy ma'lumot va soxta Telegram: haqiqiy baza va .env ishlatilmaydi.

    python -m tests.e2e_server PORT"""

import asyncio
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import uvicorn
from aiogram import Bot

from api.app import create_app
from api.deps import RateLimit, State
from config import Config
from db.database import Database
from db.migrate import migrate
from scripts import demo_data
from services.users import open_context
from tests.conftest import create_database
from tests.conftest import server as postgres
from tests.test_bot import FakeTelegram

TOKEN = "123456:E2E"  # webapp/e2e/telegram.ts dagi bilan bir xil


async def serve(url: str, folder: Path, port: int) -> None:
    now = datetime.now(UTC)
    await asyncio.to_thread(migrate, url, folder, now)
    config = Config(
        telegram_token=TOKEN, anthropic_api_key="", claude_model="", openai_api_key="", transcribe_model="",
        database_url=url, backup_dir=folder, default_tz="Asia/Tashkent", allowed_users=frozenset({1, 2}), owner_id=None,
    )
    async with Database(url) as db, Bot(TOKEN, session=FakeTelegram()) as bot:
        ctx = await open_context(db, 1, now, name="Videograf")
        await demo_data.add(ctx, {kind: [] for kind in demo_data.ORDER})
        state = State(db, bot, config)
        state.auth_limit = RateLimit(10_000)  # testlar har ekranda qayta kiradi
        app = create_app(state)
        await uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning")).serve()


def main() -> None:
    running = postgres.__wrapped__()
    url = next(running)
    try:
        with tempfile.TemporaryDirectory() as folder:
            asyncio.run(serve(create_database(url, "e2e"), Path(folder), int(sys.argv[1])))
    finally:
        next(running, None)


if __name__ == "__main__":
    main()
