"""Eksport uchun barcha ma'lumotlar."""

from db import queries
from services import assets, clients, finance, planner, projects, users
from services.context import Ctx


async def get_export_data(ctx: Ctx) -> dict[str, list[dict]]:
    async with ctx.db.read() as conn:
        payments = await queries.list_money(conn, "payments", ctx.user_id)
        expenses = await queries.list_money(conn, "expenses", ctx.user_id)
    return {
        "projects": await projects.find_projects(ctx),
        "payments": payments,
        "expenses": expenses,
        "debts": (await finance.get_debts(ctx))["debts"],
        "equipment": await assets.list_equipment(ctx),
        "files": await assets.find_files(ctx),
    }


async def get_full_export(ctx: Ctx) -> dict:
    """JSON uchun: foydalanuvchining hamma yozuvi, ichki ustunlarsiz."""
    data = {
        "exported_at": ctx.stamp,
        "settings": await users.get_settings(ctx),
        "clients": await clients.find_clients(ctx),
        **await get_export_data(ctx),
        "tasks": await planner.list_tasks(ctx, include_done=True),
        "reminders": await planner.list_reminders(ctx),
        "templates": await planner.list_templates(ctx),
    }
    return {
        key: [{k: v for k, v in row.items() if k not in ("user_id", "name_key")} for row in value]
        if isinstance(value, list) else value
        for key, value in data.items()
    }
