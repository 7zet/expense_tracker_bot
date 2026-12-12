"""Mijozlar."""

from aiosqlite import Connection

from db import crud, queries
from services import fields, records
from services.context import Ctx
from services.errors import Ambiguous
from services.projects_view import present
from services.text import matches, name_key


async def resolve(
    conn: Connection,
    ctx: Ctx,
    name: str,
    *,
    phone: str | None = None,
    notes: str | None = None,
    force_new: bool = False,
) -> tuple[dict, bool]:
    """Ism bo'yicha mavjud mijozni topadi yoki yaratadi: (mijoz, yangi_yaratildimi).
    O'xshash, lekin aniq mos bo'lmagan ism topilsa taxmin qilmaydi, Ambiguous beradi."""
    if not force_new and isinstance(name, str) and name_key(name):
        everyone = await crud.list_rows(conn, "clients", ctx.user_id)
        exact = [c for c in everyone if name_key(c["name"]) == name_key(name)]
        if len(exact) == 1:
            client = exact[0]
            if phone and not client["phone"]:
                client = await _fill_phone(conn, ctx, client["id"], phone)
            return client, False
        similar = exact or [
            c for c in everyone if matches(name, c["name"]) or matches(c["name"], name)
        ]
        if similar:
            names = ", ".join(f"#{c['id']} {c['name']}" for c in similar)
            raise Ambiguous(
                f"\"{name}\" uchun o'xshash mijozlar bor: {names}. Shulardan birimi yoki yangimi?",
                [{"id": c["id"], "name": c["name"], "phone": c["phone"]} for c in similar],
            )
    values = {"name": name, "phone": phone, "notes": notes}
    return await records.insert(conn, ctx, "client", values), True


async def _fill_phone(conn: Connection, ctx: Ctx, client_id: int, phone: str) -> dict:
    data = fields.clean(ctx, "client", {"phone": phone}, partial=True)
    await crud.update(conn, "clients", ctx.user_id, client_id, data)
    return await records.require(conn, ctx, "client", client_id)


async def add_client(
    ctx: Ctx, name: str, *, phone: str | None = None, notes: str | None = None,
    force_new: bool = False,
) -> dict:
    """Natijadagi created=False: bunday mijoz oldindan bor edi."""
    async with ctx.db.transaction() as conn:
        client, created = await resolve(
            conn, ctx, name, phone=phone, notes=notes, force_new=force_new
        )
    return {**client, "created": created}


async def find_clients(ctx: Ctx, query: str | None = None) -> list[dict]:
    async with ctx.db.read() as conn:
        everyone = await crud.list_rows(conn, "clients", ctx.user_id)
    if not query:
        return everyone
    digits = "".join(ch for ch in query if ch.isdigit())
    return [
        c
        for c in everyone
        if matches(query, c["name"])
        or (len(digits) >= 4 and digits in "".join(filter(str.isdigit, c["phone"] or "")))
    ]


async def get_client_history(ctx: Ctx, client_id: int) -> dict:
    """Mijozning barcha loyihalari, jami to'lovi va qarzi."""
    async with ctx.db.read() as conn:
        client = await records.require(conn, ctx, "client", client_id)
        rows = await queries.list_projects(conn, ctx.user_id, client_id=client_id)
    projects = [present(row) for row in rows]
    return {
        "client": client,
        "projects": projects,
        "total_paid": sum(p["paid"] for p in projects),
        "total_debt": sum(p["debt"] for p in projects),
    }
