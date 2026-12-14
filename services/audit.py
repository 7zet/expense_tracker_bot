"""Amallar jurnali: kim, qachon, qayerdan nimani o'zgartirdi."""

from typing import Any

from db import queries
from db.database import Connection
from services.context import Ctx


async def log(
    conn: Connection, ctx: Ctx, action: str, kind: str, record_id: int | None = None,
    data: dict[str, Any] | None = None, *, before: dict[str, Any] | None = None, **undo: Any,
) -> None:
    """Amal bilan bitta tranzaksiyada chaqiriladi: amal bekor bo'lsa, jurnalga ham tushmaydi.
    before: o'zgargan ustunlarning oldingi qiymati (o'chirishda butun qator), undo: qaytarishga
    kerakli boshqa ma'lumot. Ikkalasi ham faqat ctx.journal uchun."""
    if ctx.journal is not None:
        ctx.journal.append({"action": action, "kind": kind, "id": record_id, "before": before, **undo})
    await queries.add_audit(conn, ctx.user_id, ctx.source, action, kind, record_id, data or {}, ctx.stamp)


async def recent(ctx: Ctx, limit: int = 50) -> list[dict]:
    async with ctx.db.read() as conn:
        return await queries.list_audit(conn, ctx.user_id, limit)
