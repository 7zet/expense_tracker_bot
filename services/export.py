"""Eksport uchun barcha ma'lumotlar."""

from db import queries
from services import assets, finance, projects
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
