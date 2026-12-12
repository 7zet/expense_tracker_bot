"""Bot o'zi yuboradigan xabarlar. Har daqiqada tick() chaqiriladi va har bir
foydalanuvchi uchun uning mahalliy vaqtida nima yuborish kerakligini hal qiladi.

Xabar yuborilgandan KEYIN belgilanadi: aloqa uzilsa, keyingi daqiqada qayta uriniladi."""

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, time, timedelta

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramNotFound
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from agent.types import Attachment
from bot import render
from bot.sending import send_attachment, send_text
from db.database import Database
from reports.build import report_chart
from services import assets, notifications, overview, planner, users
from services.context import Ctx

log = logging.getLogger(__name__)

WEEKLY_AT, ALERTS_AT, MONTHLY_AT, CHECKLIST_AT = time(9), time(10), time(10), time(20)
AUTO = "[avtomatik xabar]"
# Bu xatolarda qayta urinish foydasiz: foydalanuvchi botni bloklagan yoki chat yo'q
PERMANENT = (TelegramForbiddenError, TelegramBadRequest, TelegramNotFound)


class Notifier:
    def __init__(self, db: Database, bot: Bot, allowed: frozenset[int] = frozenset()):
        self._db = db
        self._bot = bot
        self._allowed = allowed

    async def tick(self, now: datetime) -> None:
        for ctx, settings in await users.all_contexts(self._db, now):
            if self._allowed and ctx.user_id not in self._allowed:
                continue
            for job in (self._reminders, self._brief, self._weekly, self._monthly, self._alerts, self._checklist):
                try:
                    await job(ctx, settings)
                except Exception:
                    # Bitta xabar yoki foydalanuvchidagi xato qolganlarini to'xtatmasin
                    log.exception("avtomatik xabar xatosi user=%s job=%s", ctx.user_id, job.__name__)

    # --- yordamchilar ---

    def _due(self, ctx: Ctx, settings: dict, at: time, hours: int) -> bool:
        """Vaqti keldimi. Bot o'chib turgan bo'lsa, hours soatgacha kechikib ham yuboriladi.
        Shu vaqtdan keyin ro'yxatdan o'tgan odamga o'sha kungi xabar bormaydi."""
        planned = datetime.combine(ctx.today, at, ctx.tz)
        created = datetime.fromisoformat(settings["created_at"])
        return created <= planned <= ctx.now < planned + timedelta(hours=hours)

    async def _once(
        self, ctx: Ctx, key: str, build: Callable[[], Awaitable[str | None]]
    ) -> bool:
        """Xabarni bir marta yuboradi. build None qaytarsa, yuboradigan narsa yo'q."""
        if await notifications.was_sent(ctx, key):
            return False
        text = await build()
        sent = text is not None and await self._send(ctx, text)
        await notifications.mark_sent(ctx, key)
        return sent

    async def _send(self, ctx: Ctx, text: str) -> bool:
        """False: yetkazib bo'lmaydi. Vaqtinchalik xatoda exception chiqadi va qayta uriniladi."""
        try:
            await send_text(self._bot, ctx.user_id, text)
        except PERMANENT as error:
            log.warning("xabar yetkazilmadi user=%s: %s", ctx.user_id, type(error).__name__)
            return False
        log.info("avtomatik xabar yuborildi user=%s", ctx.user_id)
        # "Uni ertaga yana eslat" desa, agent nima haqidaligini bilsin
        await users.save_exchange(ctx, AUTO, text)
        return True

    # --- xabarlar ---

    async def _reminders(self, ctx: Ctx, settings: dict) -> None:
        for reminder in await planner.get_user_due_reminders(ctx):
            await self._send(ctx, render.reminder(reminder))
            await planner.mark_reminder_sent(ctx, reminder["id"])

    async def _brief(self, ctx: Ctx, settings: dict) -> None:
        if not settings["brief_enabled"] or not self._due(ctx, settings, time.fromisoformat(settings["brief_time"]), 3):
            return

        async def build() -> str:
            return render.brief(await overview.get_day_overview(ctx), settings["name"], settings["brief_time"])

        await self._once(ctx, f"brief:{ctx.today}", build)

    async def _weekly(self, ctx: Ctx, settings: dict) -> None:
        if ctx.today.weekday() != 0 or not self._due(ctx, settings, WEEKLY_AT, 12):
            return

        async def build() -> str | None:
            data = await overview.get_last_week_report(ctx)
            return None if _empty(data["current"]) else render.summary(
                data["current"], data["previous"], title="Haftalik hisobot")

        await self._once(ctx, f"weekly:{ctx.today}", build)

    async def _monthly(self, ctx: Ctx, settings: dict) -> None:
        if ctx.today.day != 1 or not self._due(ctx, settings, MONTHLY_AT, 12):
            return
        data = await overview.get_last_month_report(ctx)
        current = data["current"]

        async def build() -> str | None:
            return None if _empty(current) else render.summary(current, data["previous"], title="Oylik hisobot")

        if await self._once(ctx, f"monthly:{ctx.today}", build):
            # Matn yetib bordi: grafikdagi xato uni takror yuborishga sabab bo'lmaydi
            image = await report_chart(ctx, current["start"], current["end"])
            if image:
                name = f"hisobot_{current['start']}_{current['end']}.png"
                await send_attachment(self._bot, ctx.user_id, Attachment(name, image))

    async def _alerts(self, ctx: Ctx, settings: dict) -> None:
        """Brif yoqilgan bo'lsa, deadline, ijara va fayllar har kuni brifda bor: bu yerda faqat qarz."""
        if not self._due(ctx, settings, ALERTS_AT, 8):
            return
        keys: list[str] = []

        async def build() -> str | None:
            data = await notifications.get_alerts(ctx, only_debts=settings["brief_enabled"])
            keys.extend(data["keys"])
            return render.alerts(data) if keys else None

        if await self._once(ctx, f"alerts:{ctx.today}", build):
            await notifications.mark_sent(ctx, *keys)

    async def _checklist(self, ctx: Ctx, settings: dict) -> None:
        if not self._due(ctx, settings, CHECKLIST_AT, 4):
            return
        data = await assets.get_shoot_checklist(ctx)
        if not data["shoots"]:
            return  # belgilanmaydi: s'yomka kechqurun qo'shilsa ham checklist boradi

        async def build() -> str:
            return render.checklist(data)

        await self._once(ctx, f"checklist:{data['date']}", build)


def _empty(summary: dict) -> bool:
    return not summary["income"] and not summary["expense"]


def start_scheduler(notifier: Notifier) -> AsyncIOScheduler:
    async def job() -> None:
        await notifier.tick(datetime.now(UTC))

    scheduler = AsyncIOScheduler(timezone=UTC)
    # max_instances=1: oldingi tick tugamaguncha yangisi boshlanmaydi, takror xabar bo'lmaydi
    scheduler.add_job(job, "cron", second=0, max_instances=1, coalesce=True, misfire_grace_time=60)
    scheduler.start()
    return scheduler
