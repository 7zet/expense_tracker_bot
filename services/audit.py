"""Amallar jurnali: kim, qachon, qayerdan nimani o'zgartirdi."""

from typing import Any

from db import queries
from db.database import Connection
from services.context import Ctx


async def log(
    conn: Connection, ctx: Ctx, action: str, kind: str, record_id: int | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    """Amal bilan bitta tranzaksiyada chaqiriladi: amal bekor bo'lsa, jurnalga ham tushmaydi."""
    await queries.add_audit(conn, ctx.user_id, ctx.source, action, kind, record_id, data or {}, ctx.stamp)


async def recent(ctx: Ctx, limit: int = 50) -> list[dict]:
    async with ctx.db.read() as conn:
        return await queries.list_audit(conn, ctx.user_id, limit)
