"""Qo'ng'iroq jarayoni: python -m calls. Akkaunt ulanmagan bo'lsa, kutib turadi va ulangach o'zi boshlaydi."""

import asyncio
import logging
import signal
import sys
from contextlib import suppress
from datetime import UTC, datetime, timedelta

import aiohttp
import openai
from aiogram import Bot

from bot.alerts import owner_alerts
from calls import account
from calls.dialer import Dialer, SignedOut
from calls.voice import ElevenLabsSpeaker, OpenAISpeaker, Voice
from calls.worker import Caller
from config import Config, load_config, setup_logging
from db.database import Database
from db.migrate import migrate
from services import calls

log = logging.getLogger("caller")

POLL = 5  # soniya
WAIT = 30
BEAT = timedelta(minutes=1)


async def serve(config: Config, db: Database, bot: Bot, stop: asyncio.Event, login: account.Account) -> None:
    """Bitta ulanish davomida ishlaydi. Aloqa uzilsa yoki xato bo'lsa, chaqiruvchi qaytadan ulaydi."""
    dialer = Dialer(login)
    ready: asyncio.Future[Caller] = asyncio.get_running_loop().create_future()

    async def on_message(user_id: int) -> str | None:
        return await (await ready).greet(user_id, datetime.now(UTC))

    try:
        me = await dialer.open(on_message)
        async with (
            openai.AsyncOpenAI(api_key=config.openai_api_key, timeout=30.0, max_retries=1) as client,
            aiohttp.ClientSession() as session,
        ):
            speakers = [OpenAISpeaker(client, config.speech_model)]
            if config.elevenlabs_api_key:
                speakers.insert(0, ElevenLabsSpeaker(
                    session, config.elevenlabs_api_key, config.elevenlabs_model, config.elevenlabs_voice))
            caller = Caller(db, bot, dialer, Voice(*speakers), me, config.allowed_users)
            ready.set_result(caller)
            log.info("qo'ng'iroq akkaunti ulandi: id=%s", me["id"])
            beat = None
            while not stop.is_set():
                now = datetime.now(UTC)
                if beat is None or now - beat >= BEAT:
                    if not await dialer.alive():
                        raise SignedOut
                    await calls.announce(db, now, me)
                    beat = now
                if not await caller.step(now):
                    await _pause(stop, POLL)
    finally:
        ready.cancel()
        await dialer.close()


async def _pause(stop: asyncio.Event, seconds: float) -> None:
    with suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), seconds)


async def main() -> None:
    config = load_config()
    if missing := [n for n, v in (("TELEGRAM_TOKEN", config.telegram_token), ("OPENAI_API_KEY", config.openai_api_key))
                   if not v]:
        sys.exit(f".env faylda to'ldirilmagan: {', '.join(missing)}")
    await asyncio.to_thread(migrate, config.database_url, config.backup_dir, datetime.now())
    stop = asyncio.Event()
    for name in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(name, stop.set)
    async with (
        Database(config.database_url) as db,
        Bot(config.telegram_token) as bot,
        owner_alerts(bot, config.owner_id, "caller"),
    ):
        told = False
        while not stop.is_set():
            if (login := account.load(account.folder())) is None:
                if not told:
                    log.info("qo'ng'iroq akkaunti ulanmagan: python -m calls.login")
                    told = True
                await _pause(stop, WAIT)
                continue
            try:
                await serve(config, db, bot, stop, login)
            except SignedOut:
                log.error("qo'ng'iroq akkauntidan chiqib ketilgan, qaytadan kirish kerak")
                await _pause(stop, WAIT * 10)
            except Exception:
                log.exception("qo'ng'iroq akkaunti uzildi, qayta ulanadi")
                await _pause(stop, WAIT)


if __name__ == "__main__":
    setup_logging()
    asyncio.run(main())
