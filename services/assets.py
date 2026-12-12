"""Texnika va fayllar."""

from datetime import date, timedelta

from db import crud, queries
from services import fields, projects, records
from services.context import Ctx
from services.text import matches

CHECKLIST = (
    "Batareyalarni zaryadlash",
    "Xotira kartalarni bo'shatish",
    "Linzalarni tozalash",
)


async def add_equipment(
    ctx: Ctx, name: str, category: str, *, status: str = fields.AVAILABLE, **values
) -> dict:
    return await records.add(
        ctx, "equipment", {"name": name, "category": category, "status": status, **values}
    )


async def list_equipment(
    ctx: Ctx, query: str | None = None, *, status: str | None = None, category: str | None = None
) -> list[dict]:
    if status is not None:
        status = fields.one_of(fields.EQUIPMENT_STATUSES)(status, ctx)
    if category is not None:
        category = fields.one_of(fields.EQUIPMENT_CATEGORIES)(category, ctx)
    async with ctx.db.read() as conn:
        rows = await crud.list_rows(conn, "equipment", ctx.user_id)
    return [
        r
        for r in rows
        if (status is None or r["status"] == status)
        and (category is None or r["category"] == category)
        and (not query or matches(query, r["name"], r["serial"], r["holder"]))
    ]


async def get_equipment_returns(ctx: Ctx, within_days: int = 1) -> list[dict]:
    """Qaytarish muddati yaqin yoki o'tgan ijaralar (berilgan ham, olingan ham)."""
    limit = (ctx.today + timedelta(days=within_days)).isoformat()
    found = [
        {**r, "days_left": (date.fromisoformat(r["return_date"]) - ctx.today).days}
        for r in await list_equipment(ctx)
        if r["status"] in (fields.RENTED_OUT, fields.RENTED_IN)
        and r["return_date"]
        and r["return_date"] <= limit
    ]
    return sorted(found, key=lambda r: r["days_left"])


async def get_shoot_checklist(ctx: Ctx, day: str | date | None = None) -> dict:
    """Default: ertangi s'yomka. Qo'ldagi texnika: o'ziniki va ijaraga olingani."""
    day = fields.day(day or ctx.today + timedelta(days=1))
    return {
        "date": day,
        "shoots": await projects.get_schedule(ctx, day, day),
        "equipment": [
            r
            for r in await list_equipment(ctx)
            if r["status"] in (fields.AVAILABLE, fields.RENTED_IN)
        ],
        "steps": list(CHECKLIST),
    }


async def add_file_record(
    ctx: Ctx, project_id: int, disk: str, *, has_backup: bool = False, **values
) -> dict:
    return await records.add(
        ctx, "file", {"project_id": project_id, "disk": disk, "has_backup": has_backup, **values}
    )


async def find_files(
    ctx: Ctx, query: str | None = None, *, project_id: int | None = None
) -> list[dict]:
    async with ctx.db.read() as conn:
        rows = await queries.list_files(conn, ctx.user_id)
    return [
        {**r, "has_backup": bool(r["has_backup"])}
        for r in rows
        if (project_id is None or r["project_id"] == project_id)
        and (not query or matches(query, r["client_name"], r["project_title"], r["disk"], r["path"]))
    ]


async def get_file_alerts(ctx: Ctx) -> dict:
    """to_delete: o'chirish sanasi kelganlar; no_backup: topshirilmagan va zaxirasizlar."""
    files = await find_files(ctx)
    today = ctx.today.isoformat()
    return {
        "to_delete": [f for f in files if f["delete_after"] and f["delete_after"] <= today],
        "no_backup": [
            f for f in files if not f["has_backup"] and f["project_status"] not in projects.CLOSED
        ],
    }
