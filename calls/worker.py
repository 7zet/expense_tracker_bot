"""Navbatdagi qo'ng'iroqlarni bajaradi. Bir vaqtda bitta: akkaunt bitta."""

import logging
from datetime import datetime, timedelta
from typing import Any, Protocol

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from calls.voice import script
from db.database import Database
from services import calls, jobs, notifications, users
from services.context import Ctx

log = logging.getLogger(__name__)

HELP = (
    "📞 Sizga qo'ng'iroq qila olmadim. {who} ga istalgan xabar yozing, uni kontaktga qo'shing va Telegram "
    "sozlamalarida Maxfiylik -> Qo'ng'iroqlar bo'limida kontaktlarga ruxsat bering. Keyin /qongiroq dan sinab ko'ring."
)
HELLO = (
    "Salom! Eslatma vaqti kelganda sizga shu akkauntdan qo'ng'iroq qilaman. "
    "Meni kontaktga qo'shib qo'ying va botda /qongiroq orqali sinab ko'ring."
)


class Phone(Protocol):
    async def knows(self, user_id: int) -> bool: ...
    async def ring(self, user_id: int, sound: bytes) -> str: ...


class Caller:
    def __init__(self, db: Database, bot: Bot, phone: Phone, voice: Any, account: dict,
                 allowed: frozenset[int] = frozenset()):
        self._db, self._bot, self._phone, self._voice = db, bot, phone, voice
        self._account, self._allowed = account, allowed

    async def greet(self, user_id: int, now: datetime) -> str | None:
        """Akkauntga birinchi marta yozgan bot foydalanuvchisiga javob. Begonalarga javob berilmaydi."""
        if (found := await users.find_context(self._db, user_id, now)) is None:
            return None
        if await notifications.was_sent(found[0], "caller_hello"):
            return None
        await notifications.mark_sent(found[0], "caller_hello")
        return HELLO

    async def step(self, now: datetime) -> bool:
        """Bitta qo'ng'iroq. False: navbat bo'sh."""
        if (job := await jobs.claim(self._db, now, calls=True)) is None:
            return False
        try:
            status, error = await self._call(job, now)
        except Exception as failure:
            status, error = "retry", type(failure).__name__
            log.exception("qo'ng'iroq xatosi")
        if status == "retry" and job["attempts"] < calls.RINGS:
            await jobs.retry(self._db, job, now, error, delay=calls.AGAIN - timedelta(seconds=10))
        else:
            await jobs.finish(self._db, job, now, status="failed" if status == "retry" else status, error=error)
        log.info("qo'ng'iroq #%s user=%s: %s", job["id"], job["user_id"], error or status)
        return True

    async def _call(self, job: dict, now: datetime) -> tuple[str, str | None]:
        """(ish holati, izoh). "retry": yana bir marta uriniladi."""
        user_id, payload = job["user_id"], job["payload"]
        test = payload["reason"] == "test"
        found = await users.find_context(self._db, user_id, now)
        if found is None or self._allowed and user_id not in self._allowed:
            return "cancelled", "ruxsat yo'q"
        ctx, settings = found
        titles = await calls.titles(ctx, payload)
        if not test and (not settings["calls_enabled"] or calls.is_quiet(ctx) or not titles):
            return "cancelled", "endi kerak emas"
        if not await self._phone.knows(user_id):
            await self._explain(ctx, always=test)
            return "failed", "akkauntga yozmagan"
        sound = await self._voice.speak(script(payload["reason"], titles, settings["language"]), settings["language"])
        result = await self._phone.ring(user_id, sound)
        if result == "forbidden":
            await self._explain(ctx, always=test)
            return "failed", "maxfiylik ruxsat bermaydi"
        if result == "missed":
            return "retry", "javob bermadi"
        if result == "dropped":
            return "retry", "javob berildi, lekin aloqa ulanmadi"
        return "done", "rad etildi yoki band" if result == "declined" else None

    async def _explain(self, ctx: Ctx, *, always: bool) -> None:
        """Har eslatmada bezovta qilmaslik uchun haftada bir marta, sinovda esa har safar."""
        if not always and await notifications.was_sent(ctx, "caller_help", cooldown=timedelta(days=7)):
            return
        who = f"@{self._account['username']}" if self._account["username"] else self._account["name"]
        try:
            await self._bot.send_message(ctx.user_id, HELP.format(who=who))
        except TelegramAPIError as error:
            log.warning("qo'ng'iroq yordami yetmadi: %s", type(error).__name__)
            return
        await notifications.mark_sent(ctx, "caller_help")
