"""Barcha yozuv turlari uchun umumiy amallar: qo'shish, tahrirlash, oxirgilar, o'chirish."""

import secrets
import sqlite3
from datetime import timedelta
from typing import Any

from aiosqlite import Connection

from db import crud, queries
from services import fields
from services.context import Ctx, utc_iso
from services.errors import InvalidInput, NotFound
from services.text import human_date, money, name_key

CONFIRM_TTL = timedelta(minutes=15)


async def require(conn: Connection, ctx: Ctx, kind: str, record_id: int) -> dict:
    spec = fields.kind_of(kind)
    row = await crud.get(conn, spec.table, ctx.user_id, record_id)
    if row is None:
        raise NotFound(f"{spec.label} #{record_id} topilmadi")
    return row


async def _prepare(conn: Connection, ctx: Ctx, kind: str, data: dict) -> dict:
    """Bog'langan yozuvlar shu foydalanuvchiniki ekanini tekshiradi."""
    for column, parent in (("client_id", "client"), ("project_id", "project")):
        if data.get(column) is not None:
            await require(conn, ctx, parent, data[column])
    if kind == "template" and "name" in data:
        data["name_key"] = name_key(data["name"])
    if kind == "equipment" and data.get("status") == fields.AVAILABLE:
        data.update(holder=None, return_date=None)
    if kind == "reminder" and "remind_at" in data:
        data["sent_at"] = None
    return data


async def insert(conn: Connection, ctx: Ctx, kind: str, values: dict, **extra: Any) -> dict:
    """extra: foydalanuvchi bera olmaydigan, servis qo'yadigan ustunlar."""
    data = await _prepare(conn, ctx, kind, fields.clean(ctx, kind, values))
    table = fields.KINDS[kind].table
    record_id = await crud.insert(
        conn, table, ctx.user_id, {**data, **extra, "created_at": ctx.stamp}
    )
    return await require(conn, ctx, kind, record_id)


async def add(ctx: Ctx, kind: str, values: dict) -> dict:
    async with ctx.db.transaction() as conn:
        return await insert(conn, ctx, kind, values)


async def update(ctx: Ctx, kind: str, record_id: int, changes: dict) -> dict:
    """None qiymati ixtiyoriy maydonni tozalaydi."""
    if not changes:
        raise InvalidInput("O'zgartirish uchun hech narsa berilmadi")
    async with ctx.db.transaction() as conn:
        await require(conn, ctx, kind, record_id)
        data = await _prepare(conn, ctx, kind, fields.clean(ctx, kind, changes, partial=True))
        try:
            await crud.update(conn, fields.KINDS[kind].table, ctx.user_id, record_id, data)
        except sqlite3.IntegrityError:
            if kind != "template":
                raise
            raise InvalidInput("Bu nomli shablon allaqachon bor") from None
        return await require(conn, ctx, kind, record_id)


def describe(ctx: Ctx, kind: str, row: dict) -> str:
    """Yozuvning bir qatorli tavsifi (tasdiqlash va ro'yxatlar uchun)."""
    match kind:
        case "payment":
            body = f"{money(row['amount'])}, {human_date(row['paid_on'])}"
        case "expense":
            body = f"{money(row['amount'])}, {row['description'] or row['category']}, " + human_date(
                row["spent_on"]
            )
        case "project" | "task":
            body = row["title"]
        case "reminder":
            body = row["text"]
        case "file":
            body = " / ".join(filter(None, (row["disk"], row["path"])))
        case _:
            body = row["name"]
    return f"{fields.KINDS[kind].label} #{row['id']}: {body}"


async def get_recent(ctx: Ctx, limit: int = 5, kind: str | None = None) -> list[dict]:
    """Oxirgi qo'shilgan yozuvlar, eng yangisi birinchi."""
    limit = max(1, min(limit, 50))
    kinds = [kind] if kind else list(fields.KINDS)
    found = []
    async with ctx.db.read() as conn:
        for name in kinds:
            for row in await crud.recent(conn, fields.kind_of(name).table, ctx.user_id, limit):
                found.append(
                    {
                        "kind": name,
                        "id": row["id"],
                        "description": describe(ctx, name, row),
                        "created_at": row["created_at"],
                    }
                )
    # Bir amalda yaratilganlar (mijoz, loyiha, to'lov) vaqti teng: bog'liqlik tartibi KINDS'da
    order = {name: i for i, name in enumerate(fields.KINDS)}
    found.sort(key=lambda r: (r["created_at"], order[r["kind"]], r["id"]), reverse=True)
    return found[:limit]


# --- o'chirish: avval so'rov, keyin alohida tasdiq ---


async def request_delete(ctx: Ctx, kind: str, record_id: int) -> dict:
    """Hech narsani o'chirmaydi: nima o'chishini aytadi va tasdiq tokenini beradi.
    Tokenni modelga ko'rsatmaslik kerak, tasdiq faqat foydalanuvchidan keladi."""
    async with ctx.db.transaction() as conn:
        row = await require(conn, ctx, kind, record_id)
        description = describe(ctx, kind, row)
        if kind == "client":
            await _ensure_no_projects(conn, ctx, record_id)
        if kind == "project":
            n = await queries.project_children(conn, ctx.user_id, record_id)
            gone = [f"{n[k]} ta {w}" for k, w in (("payments", "to'lov"), ("files", "fayl yozuvi")) if n[k]]
            kept = [f"{n[k]} ta {w}" for k, w in (("expenses", "harajat"), ("tasks", "vazifa")) if n[k]]
            if gone:
                description += f". Birga o'chadi: {', '.join(gone)}"
            if kept:
                description += f". Loyihadan uzilib qoladi: {', '.join(kept)}"
        token = secrets.token_urlsafe(12)
        await queries.drop_expired_pending(conn, ctx.stamp)
        await crud.insert(
            conn,
            "pending_actions",
            ctx.user_id,
            {
                "token": token,
                "kind": kind,
                "record_id": record_id,
                "description": description,
                "created_at": ctx.stamp,
                "expires_at": utc_iso(ctx.now + CONFIRM_TTL),
            },
        )
    return {"token": token, "description": description}


async def pending_deletes(ctx: Ctx) -> list[dict]:
    async with ctx.db.read() as conn:
        return await queries.list_pending(conn, ctx.user_id, ctx.stamp)


async def confirm_delete(ctx: Ctx, token: str) -> str:
    async with ctx.db.transaction() as conn:
        pending = await queries.get_pending(conn, ctx.user_id, token, ctx.stamp)
        if pending is None:
            raise NotFound("Tasdiqlash muddati o'tgan yoki so'rov topilmadi")
        kind, record_id = pending["kind"], pending["record_id"]
        await queries.drop_pending(conn, ctx.user_id, token)
        await require(conn, ctx, kind, record_id)
        if kind == "client":
            await _ensure_no_projects(conn, ctx, record_id)
        if kind == "project":
            await queries.delete_project_children(conn, ctx.user_id, record_id)
        await crud.delete(conn, fields.KINDS[kind].table, ctx.user_id, record_id)
    return pending["description"]


async def cancel_delete(ctx: Ctx, token: str) -> bool:
    async with ctx.db.transaction() as conn:
        return await queries.drop_pending(conn, ctx.user_id, token)


async def _ensure_no_projects(conn: Connection, ctx: Ctx, client_id: int) -> None:
    if projects := await queries.list_projects(conn, ctx.user_id, client_id=client_id):
        raise InvalidInput(
            f"Bu mijozning {len(projects)} ta loyihasi bor, avval ularni o'chirish kerak"
        )
