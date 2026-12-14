"""Kun manzarasi: /bugun buyrug'i va ertalabki brif uchun umumiy ma'lumot.
O'chirilgan bo'limlarning ma'lumoti bo'sh qaytadi."""

from datetime import date, timedelta

from services import assets, fields, finance, planner, projects
from services.context import Ctx
from services.errors import InvalidInput


async def get_day_overview(ctx: Ctx) -> dict:
    today = ctx.today.isoformat()
    debts = await finance.get_debts(ctx) if ctx.has("finance") else {"count": 0, "total": 0}
    tasks, reminders = [], []
    if ctx.has("tasks"):
        tasks = await planner.list_tasks(ctx, due_until=today)
        reminders = [r for r in await planner.list_reminders(ctx) if r["remind_at"][:10] == today]
    return {
        "date": today,
        "shoots": await projects.get_schedule(ctx, today, today),
        "deadlines": await projects.get_deadlines(ctx),
        "tasks": tasks,
        "reminders": reminders,
        "returns": await assets.get_equipment_returns(ctx) if ctx.has("equipment") else [],
        "files": await assets.get_file_alerts(ctx) if ctx.has("files") else {"to_delete": [], "no_backup": []},
        "debt_count": debts["count"],
        "debt_total": debts["total"],
    }


async def get_week_overview(ctx: Ctx) -> dict:
    """Bugundan boshlab 7 kun."""
    end = ctx.today + timedelta(days=6)
    return {
        "shoots": await projects.get_schedule(ctx, ctx.today, end),
        "deadlines": await projects.get_deadlines(ctx, within_days=6),
    }


async def get_calendar(ctx: Ctx, start: str | date, end: str | date) -> dict:
    """Davrdagi s'yomkalar, deadline'lar (yopilganlari ham) va muddatli vazifalar."""
    start, end = fields.day(start), fields.day(end)
    if (date.fromisoformat(end) - date.fromisoformat(start)).days > 100:
        raise InvalidInput("Kalendar bir martada 100 kundan ko'p ko'rsatmaydi")
    return {
        "shoots": await projects.get_schedule(ctx, start, end),
        "deadlines": [
            p for p in await projects.find_projects(ctx)
            if p["deadline"] and start <= p["deadline"] <= end and p["status"] != fields.CANCELLED
        ],
        "tasks": [
            t for t in await planner.list_tasks(ctx, include_done=True, due_until=end) if t["due_date"] >= start
        ] if ctx.has("tasks") else [],
    }


async def get_month_report(ctx: Ctx) -> dict:
    """Joriy oy va solishtirish uchun o'tgan oyning xuddi shu kunigacha bo'lgan qismi."""
    start = ctx.today.replace(day=1)
    previous_end = start - timedelta(days=1)
    previous_start = previous_end.replace(day=1)
    same_day = min(previous_end, previous_start + (ctx.today - start))
    return {
        "current": await finance.get_summary(ctx, start, ctx.today),
        "previous": await finance.get_summary(ctx, previous_start, same_day),
    }


async def get_last_week_report(ctx: Ctx) -> dict:
    """O'tgan to'liq hafta (dushanba-yakshanba) va undan oldingisi."""
    monday = ctx.today - timedelta(days=ctx.today.weekday())
    return {
        "current": await finance.get_summary(ctx, monday - timedelta(days=7), monday - timedelta(days=1)),
        "previous": await finance.get_summary(ctx, monday - timedelta(days=14), monday - timedelta(days=8)),
    }


async def get_last_month_report(ctx: Ctx) -> dict:
    """O'tgan to'liq oy va undan oldingisi."""
    end = ctx.today.replace(day=1) - timedelta(days=1)
    previous_end = end.replace(day=1) - timedelta(days=1)
    return {
        "current": await finance.get_summary(ctx, end.replace(day=1), end),
        "previous": await finance.get_summary(ctx, previous_end.replace(day=1), previous_end),
    }
