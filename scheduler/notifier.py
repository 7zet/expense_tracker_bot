"""Bot o'zi yuboradigan xabarlar. Har daqiqada tick() ikki ish qiladi: har bir foydalanuvchining
mahalliy vaqtiga qarab kerakli ishlarni navbatga qo'yadi, keyin vaqti kelgan ishlarni bajaradi.

Navbat bazada (services/jobs.py): restartda yo'qolmaydi, aloqa uzilsa qayta uriniladi."""

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, time, timedelta

from aiogram import Bot
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNotFound,
    TelegramRetryAfter,
)
from aiogram.types import InlineKeyboardMarkup
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from agent.types import Attachment
from bot import render
from bot.sending import app_button, send_attachment, send_text, todo_rows
from db.database import Database
from modules import JOBS
from reports.build import report_chart
from services import assets, calls, jobs, notifications, overview, planner, users
from services.context import Ctx

log = logging.getLogger(__name__)

WEEKLY_AT, ALERTS_AT, MONTHLY_AT, OVERDUE_AT, CHECKLIST_AT = time(9), time(10), time(10), time(11), time(20)
AUTO = "[avtomatik xabar]"
# Bu xatolarda qayta urinish foydasiz: foydalanuvchi botni bloklagan yoki chat yo'q
PERMANENT = (TelegramForbiddenError, TelegramBadRequest, TelegramNotFound)


class Notifier:
    def __init__(
        self,
        db: Database,
        bot: Bot,
        allowed: frozenset[int] = frozenset(),
        *,
        system: dict[str, Callable[[datetime], Awaitable[None]]] | None = None,
        webapp_url: str = "",
    ):
        """system: foydalanuvchisiz kunlik ishlar (masalan zaxira nusxa), nomi bo'yicha."""
        self._db = db
        self._bot = bot
        self._allowed = allowed
        self._system = system or {}
        self._webapp_url = webapp_url

    async def tick(self, now: datetime) -> None:
        people = {
            ctx.user_id: (ctx, settings)
            for ctx, settings in await users.all_contexts(self._db, now)
            if not self._allowed or ctx.user_id in self._allowed
        }
        for ctx, settings in people.values():
            try:
                await self._plan(ctx, settings)
            except Exception:
                # Bitta foydalanuvchidagi xato qolganlarini to'xtatmasin
                log.exception("rejalash xatosi user=%s", ctx.user_id)
        for kind in self._system:
            day = now.astimezone(UTC).date()
            await jobs.enqueue(
                self._db, user_id=None, kind=kind, key=f"{kind}:{day}", now=now,
                run_at=datetime.combine(day, time(), UTC),
            )
        await jobs.clean(self._db, now)
        while job := await jobs.claim(self._db, now):
            await self._run(job, people, now)

    # --- navbatga qo'yish ---

    async def _plan(self, ctx: Ctx, settings: dict) -> None:
        for reminder in await planner.get_user_due_reminders(ctx):
            # Vaqt kalitga kiradi: eslatma ko'chirilsa, yangidan ishlaydi
            await jobs.enqueue(
                self._db, user_id=ctx.user_id, kind="reminder", now=ctx.now, run_at=ctx.now,
                key=f"reminder:{reminder['id']}:{reminder['remind_at']}", payload={"id": reminder["id"]},
            )
        if due := await notifications.get_due_tasks(ctx, untimed=settings["calls_enabled"]) if ctx.has("tasks") else []:
            await jobs.enqueue(
                self._db, user_id=ctx.user_id, kind="tasks_due", now=ctx.now, run_at=ctx.now,
                key="tasks_due:" + ",".join(map(notifications.task_key, due)), expires_at=ctx.now + timedelta(hours=1),
            )
        if settings["calls_enabled"]:
            await self._daily(ctx, settings, "overdue", OVERDUE_AT, 4)
        if settings["brief_enabled"]:
            await self._daily(ctx, settings, "brief", time.fromisoformat(settings["brief_time"]), 3)
        if ctx.today.weekday() == 0:
            await self._daily(ctx, settings, "weekly", WEEKLY_AT, 12)
        if ctx.today.day == 1:
            await self._daily(ctx, settings, "monthly", MONTHLY_AT, 12)
            await self._daily(ctx, settings, "monthly_chart", MONTHLY_AT, 12)
        await self._daily(ctx, settings, "alerts", ALERTS_AT, 8)
        # S'yomka bo'lmasa navbatga qo'yilmaydi: u kechqurun qo'shilsa ham checklist boradi
        tomorrow = ctx.today + timedelta(days=1)
        if self._window(ctx, settings, CHECKLIST_AT, 4) and (await assets.get_shoot_checklist(ctx))["shoots"]:
            await self._daily(ctx, settings, "checklist", CHECKLIST_AT, 4, day=tomorrow)

    def _window(self, ctx: Ctx, settings: dict, at: time, hours: int) -> tuple[datetime, datetime] | None:
        """Vaqti kelgan bo'lsa (boshi, oxiri). Bot o'chib turgan bo'lsa, hours soatgacha kechikib ham
        yuboriladi, lekin yarim tundan o'tmaydi: matn bugungi kun haqida.
        Shu vaqtdan keyin ro'yxatdan o'tgan odamga o'sha kungi xabar bormaydi."""
        start = datetime.combine(ctx.today, at, ctx.tz)
        midnight = datetime.combine(ctx.today + timedelta(days=1), time(), ctx.tz)
        end = min(start + timedelta(hours=hours), midnight)
        created = datetime.fromisoformat(settings["created_at"])
        return (start, end) if created <= start <= ctx.now < end else None

    async def _daily(
        self, ctx: Ctx, settings: dict, kind: str, at: time, hours: int, *, day: object = None
    ) -> None:
        if not ctx.has(JOBS.get(kind, "")):  # bo'lim o'chirilgan
            return
        if window := self._window(ctx, settings, at, hours):
            await jobs.enqueue(
                self._db, user_id=ctx.user_id, kind=kind, key=f"{kind}:{day or ctx.today}",
                now=ctx.now, run_at=window[0], expires_at=window[1],
            )

    # --- bajarish ---

    async def _run(self, job: dict, people: dict[int, tuple[Ctx, dict]], now: datetime) -> None:
        name = f"{job['kind']} #{job['id']} user={job['user_id']}"
        try:
            if job["user_id"] is None:
                if job["kind"] in self._system:
                    await self._system[job["kind"]](now)
            elif job["user_id"] not in people:
                return await jobs.finish(self._db, job, now, status="cancelled", error="ruxsat olib tashlangan")
            else:
                await getattr(self, f"_{job['kind']}")(*people[job["user_id"]], job["payload"])
        except PERMANENT as error:
            log.warning("xabar yetkazilmadi %s: %s", name, type(error).__name__)
            await jobs.finish(self._db, job, now, status="failed", error=_describe(error))
        except Exception as error:
            delay = timedelta(seconds=error.retry_after) if isinstance(error, TelegramRetryAfter) else None
            again = await jobs.retry(self._db, job, now, _describe(error), delay=delay)
            log.exception("ish xatosi %s urinish=%s %s", name, job["attempts"],
                          "qayta uriniladi" if again else "urinishlar tugadi")
        else:
            await jobs.finish(self._db, job, now)
            log.info("ish bajarildi %s", name)

    async def _send(self, ctx: Ctx, text: str, screen: str, todo: list[tuple[str, int, str]] = ()) -> None:
        """screen: xabardagi tugma ilovaning qaysi ekranini ochadi. todo: "Bajarildi" tugmasi chiqadigan ishlar."""
        app = app_button(self._webapp_url, screen)
        rows = todo_rows(todo) + (app.inline_keyboard if app else [])
        await send_text(self._bot, ctx.user_id, text, InlineKeyboardMarkup(inline_keyboard=rows) if rows else None)
        try:
            # "Uni ertaga yana eslat" desa, agent nima haqidaligini bilsin
            await users.save_exchange(ctx, AUTO, text)
        except Exception:
            # Xabar yetib bordi: tarixga yozilmagani uni takror yuborishga sabab bo'lmaydi
            log.exception("tarixga yozilmadi user=%s", ctx.user_id)

    async def _reminder(self, ctx: Ctx, settings: dict, payload: dict) -> None:
        # Navbatda turganda bekor qilingan yoki ko'chirilgan bo'lishi mumkin
        found = [r for r in await planner.get_user_due_reminders(ctx) if r["id"] == payload["id"]]
        for reminder in found:
            try:
                await self._send(ctx, render.reminder(reminder), "/calendar?tab=tasks",
                                 [("reminder", reminder["id"], reminder["text"])])
            except PERMANENT:
                await planner.mark_reminder_sent(ctx, reminder["id"])
                raise
            await planner.mark_reminder_sent(ctx, reminder["id"])
            await calls.plan(ctx, settings, "reminder", f"reminder:{reminder['id']}:{reminder['remind_at']}",
                             [("reminder", reminder["id"])])

    async def _tasks_due(self, ctx: Ctx, settings: dict, payload: dict) -> None:
        if tasks := await notifications.get_due_tasks(ctx, untimed=settings["calls_enabled"]):
            keys = [notifications.task_key(t) for t in tasks]
            await self._send(ctx, render.tasks_due(tasks), "/calendar?tab=tasks", _todo(tasks))
            await notifications.mark_sent(ctx, *keys)
            await calls.plan(ctx, settings, "due", ",".join(keys), [("task", t["id"]) for t in tasks])

    async def _overdue(self, ctx: Ctx, settings: dict, payload: dict) -> None:
        if tasks := await planner.list_tasks(ctx, due_until=ctx.today - timedelta(days=1)):
            await self._send(ctx, render.overdue(tasks), "/calendar?tab=tasks", _todo(tasks))
            await calls.plan(ctx, settings, "overdue", f"overdue:{ctx.today}", [("task", t["id"]) for t in tasks])

    async def _brief(self, ctx: Ctx, settings: dict, payload: dict) -> None:
        data = await overview.get_day_overview(ctx)
        await self._send(ctx, render.brief(data, settings["name"], settings["brief_time"]), "/")

    async def _weekly(self, ctx: Ctx, settings: dict, payload: dict) -> None:
        data = await overview.get_last_week_report(ctx)
        if not _empty(data["current"]):
            await self._send(ctx, render.summary(data["current"], data["previous"], title="Haftalik hisobot"),
                             f"/reports?period=week&day={data['current']['start']}")

    async def _monthly(self, ctx: Ctx, settings: dict, payload: dict) -> None:
        data = await overview.get_last_month_report(ctx)
        if not _empty(data["current"]):
            await self._send(ctx, render.summary(data["current"], data["previous"], title="Oylik hisobot"),
                             f"/reports?period=month&day={data['current']['start']}")

    async def _monthly_chart(self, ctx: Ctx, settings: dict, payload: dict) -> None:
        """Alohida ish: grafikdagi xato hisobot matnini takror yuborishga sabab bo'lmaydi."""
        current = (await overview.get_last_month_report(ctx))["current"]
        if image := await report_chart(ctx, current["start"], current["end"]):
            name = f"hisobot_{current['start']}_{current['end']}.png"
            await send_attachment(self._bot, ctx.user_id, Attachment(name, image))

    async def _alerts(self, ctx: Ctx, settings: dict, payload: dict) -> None:
        """Brif yoqilgan bo'lsa, deadline, ijara va fayllar har kuni brifda bor: bu yerda faqat qarz."""
        data = await notifications.get_alerts(ctx, only_debts=settings["brief_enabled"])
        if data["keys"]:
            await self._send(ctx, render.alerts(data), "/finance?tab=debts" if settings["brief_enabled"] else "/")
            await notifications.mark_sent(ctx, *data["keys"])

    async def _checklist(self, ctx: Ctx, settings: dict, payload: dict) -> None:
        data = await assets.get_shoot_checklist(ctx)
        if data["shoots"]:
            await self._send(ctx, render.checklist(data), "/equipment?tab=checklist")


def _todo(tasks: list[dict]) -> list[tuple[str, int, str]]:
    return [("task", t["id"], t["title"]) for t in tasks]


def _describe(error: Exception) -> str:
    return f"{type(error).__name__}: {error}"[:500]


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
