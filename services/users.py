"""Foydalanuvchi, sozlamalar va suhbat xotirasi."""

from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from db import crud, queries
from db.database import Database
from services import audit, fields
from services.context import Ctx, utc_iso
from services.errors import InvalidInput, NotFound

HISTORY_LIMIT = 12


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, TypeError, OSError):
        raise InvalidInput(f"Noma'lum vaqt zonasi: {name}") from None


async def open_context(
    db: Database, user_id: int, now: datetime, *, default_tz: str = "Asia/Tashkent",
    name: str | None = None,
) -> Ctx:
    """Foydalanuvchini kerak bo'lsa yaratadi va uning zonasi bilan kontekst beradi."""
    _zone(default_tz)
    async with db.transaction() as conn:
        await queries.create_user(conn, user_id, name, default_tz, utc_iso(now))
        user = await queries.get_user(conn, user_id)
    return Ctx(db, user_id, _zone(user["tz"]), now)


async def all_contexts(db: Database, now: datetime) -> list[tuple[Ctx, dict]]:
    """Scheduler uchun: har bir foydalanuvchi o'z zonasidagi kontekst va sozlamalari bilan."""
    async with db.read() as conn:
        rows = await queries.all_users(conn)
    return [
        (Ctx(db, r["id"], _zone(r["tz"]), now), {**r, "brief_enabled": bool(r["brief_enabled"])})
        for r in rows
    ]


async def get_settings(ctx: Ctx) -> dict:
    async with ctx.db.read() as conn:
        user = await queries.get_user(conn, ctx.user_id)
    if user is None:
        raise NotFound("Foydalanuvchi topilmadi")
    return {
        "name": user["name"],
        "tz": user["tz"],
        "brief_time": user["brief_time"],
        "brief_enabled": bool(user["brief_enabled"]),
    }


async def update_settings(
    ctx: Ctx,
    *,
    name: str | None = None,
    tz: str | None = None,
    brief_time: str | None = None,
    brief_enabled: bool | None = None,
) -> dict:
    values = {}
    if name is not None:
        values["name"] = fields.text(100)(name, ctx)
    if tz is not None:
        values["tz"] = _zone(tz).key
    if brief_time is not None:
        values["brief_time"] = fields.clock(brief_time)
    if brief_enabled is not None:
        values["brief_enabled"] = fields.flag(brief_enabled)
    if not values:
        raise InvalidInput("O'zgartirish uchun hech narsa berilmadi")
    async with ctx.transaction() as conn:
        await queries.update_user(conn, ctx.user_id, values)
        await audit.log(conn, ctx, "o'zgartirildi", "settings", None, values)
    return await get_settings(ctx)


async def save_exchange(ctx: Ctx, user_text: str, assistant_text: str) -> None:
    async with ctx.transaction() as conn:
        await crud.insert(
            conn,
            "messages",
            ctx.user_id,
            {"user_text": user_text, "assistant_text": assistant_text, "created_at": ctx.stamp},
        )
        await queries.trim_messages(conn, ctx.user_id, HISTORY_LIMIT)


async def get_history(ctx: Ctx) -> list[dict]:
    """Oxirgi almashinuvlar, eskisidan yangisiga."""
    async with ctx.db.read() as conn:
        rows = await queries.last_messages(conn, ctx.user_id, HISTORY_LIMIT)
    return [{"user": r["user_text"], "assistant": r["assistant_text"]} for r in rows]


async def reset_history(ctx: Ctx) -> None:
    async with ctx.transaction() as conn:
        await queries.clear_messages(conn, ctx.user_id)
