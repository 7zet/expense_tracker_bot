"""Telegram akkaunt orqali shaxsiy qo'ng'iroq. Telethon va py-tgcalls faqat shu faylda ishlatiladi."""

import asyncio
import logging
import tempfile
from collections.abc import Awaitable, Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

from ntgcalls import MediaSource
from pytgcalls import PyTgCalls
from pytgcalls.exceptions import CallBusy, CallDeclined, CallDiscarded, NotInCallError, TimedOutAnswer
from pytgcalls.types import CallConfig, ChatUpdate, StreamEnded
from pytgcalls.types.raw import AudioParameters, AudioStream, Stream
from telethon import TelegramClient, events
from telethon.errors import UserBlockedError, UserPrivacyRestrictedError

from calls.account import Account
from calls.voice import RATE

log = logging.getLogger(__name__)

RING_SECONDS = 40


class SignedOut(Exception):
    """Akkaunt sessiyasi yopilgan: qaytadan kirish kerak."""


class Dialer:
    def __init__(self, account: Account):
        self._client = TelegramClient(
            str(account.session), account.api_id, account.api_hash, device_model="Videograf", flood_sleep_threshold=0,
        )
        self._calls: Any = None
        self._ended: dict[int, asyncio.Event] = {}

    async def open(self, on_message: Callable[[int], Awaitable[str | None]]) -> dict:
        """on_message: akkauntga yozgan odamning ID'si -> javob matni yoki None."""
        await self._client.connect()
        if not await self._client.is_user_authorized():
            raise SignedOut
        me = await self._client.get_me()

        async def greet(event: Any) -> None:
            if event.is_private and (text := await on_message(event.sender_id)):
                await event.respond(text)

        self._client.add_event_handler(greet, events.NewMessage(incoming=True))
        # Oldin yozgan odamlar: ularsiz Telegram faqat ID bo'yicha qo'ng'iroq qildirmaydi
        await self._client.get_dialogs(limit=200)
        self._calls = PyTgCalls(self._client)

        async def watch(_: Any, update: Any) -> None:
            ended = isinstance(update, StreamEnded) or (
                isinstance(update, ChatUpdate) and bool(update.status & ChatUpdate.Status.LEFT_CALL)
            )
            if ended and (event := self._ended.get(update.chat_id)):
                event.set()

        self._calls.on_update()(watch)
        await self._calls.start()
        return {"id": me.id, "name": me.first_name, "username": me.username}

    async def alive(self) -> bool:
        return self._client.is_connected() and await self._client.is_user_authorized()

    async def knows(self, user_id: int) -> bool:
        try:
            await self._client.get_input_entity(user_id)
        except ValueError:
            return False
        return True

    async def ring(self, user_id: int, sound: bytes) -> str:
        """answered, missed, declined, dropped yoki forbidden. Boshqa xatolar tashqariga chiqadi."""
        ended = self._ended[user_id] = asyncio.Event()
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "ovoz.raw"
            file.write_bytes(sound)
            stream = Stream(microphone=AudioStream(MediaSource.FILE, str(file), AudioParameters(RATE, 1)))
            try:
                await self._calls.play(user_id, stream, CallConfig(timeout=RING_SECONDS))
                with suppress(TimeoutError):
                    await asyncio.wait_for(ended.wait(), len(sound) / 2 / RATE + 5)
            except TimedOutAnswer:
                return "missed"
            except (CallBusy, CallDeclined) as error:  # rad etish ham Telegram'da "band" bo'lib keladi
                log.info("qo'ng'iroq olinmadi: %s", type(error).__name__)
                return "declined"
            except CallDiscarded:  # javob berildi, lekin ovoz ulanguncha uzildi
                return "dropped"
            except (UserPrivacyRestrictedError, UserBlockedError):
                return "forbidden"
            finally:
                self._ended.pop(user_id, None)
                try:
                    with suppress(NotInCallError):
                        if user_id in await self._calls.calls:
                            await self._calls.leave_call(user_id)
                finally:
                    # Telegram so'rovni rad etsa, py-tgcalls 3.0.1 kalitni xotirada qoldiradi va keyingi
                    # qo'ng'iroqlar shu odamga DH_G_A_HASH_INVALID bilan to'xtaydi
                    self._calls._p2p_configs.pop(user_id, None)
        return "answered"

    async def close(self) -> None:
        await self._client.disconnect()
