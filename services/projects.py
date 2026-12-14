"""Loyihalar: yaratish, holat, qidirish va s'yomka kalendari."""

from datetime import date, timedelta

from db import crud, queries
from db.database import Connection
from services import audit, clients, fields, records
from services.context import Ctx
from services.errors import InvalidInput, NotFound
from services.projects_view import present
from services.text import matches

CLOSED = (fields.DELIVERED, fields.CANCELLED)


async def load(conn: Connection, ctx: Ctx, project_id: int) -> dict:
    row = await queries.get_project(conn, ctx.user_id, project_id)
    if row is None:
        raise NotFound(f"Loyiha #{project_id} topilmadi")
    return present(row)


async def _conflicts(conn: Connection, ctx: Ctx, project: dict) -> list[dict]:
    if not project["shoot_date"] or project["status"] == fields.CANCELLED:
        return []
    same_day = await queries.list_projects(
        conn, ctx.user_id, shoot_from=project["shoot_date"], shoot_to=project["shoot_date"]
    )
    return [
        present(p)
        for p in same_day
        if p["id"] != project["id"] and p["status"] != fields.CANCELLED
    ]


async def create_project(
    ctx: Ctx,
    *,
    type: str,
    client_name: str | None = None,
    client_id: int | None = None,
    client_phone: str | None = None,
    new_client: bool = False,
    title: str | None = None,
    advance: int | None = None,
    advance_method: str | None = None,
    **values,
) -> dict:
    """Mijoz, loyiha va avans bitta tranzaksiyada: yo hammasi yoziladi, yo hech biri.
    Natijadagi conflicts: shu kungi boshqa s'yomkalar (loyiha baribir saqlanadi)."""
    if (client_id is None) == (client_name is None):
        raise InvalidInput("client_id yoki client_name dan bittasi kerak")
    async with ctx.transaction() as conn:
        if client_id is not None:
            client, created = await records.require(conn, ctx, "client", client_id), False
        else:
            client, created = await clients.resolve(
                conn, ctx, client_name, phone=client_phone, force_new=new_client
            )
        values = {
            **values,
            "client_id": client["id"],
            "type": type,
            "title": title or f"{client['name']} ({type})",
        }
        row = await records.insert(conn, ctx, "project", values, status=fields.NEW)
        await _log_status(conn, ctx, row["id"], None, fields.NEW, ctx.today.isoformat())
        payment = None
        if advance is not None:
            payment = await records.insert(
                conn,
                ctx,
                "payment",
                {
                    "project_id": row["id"],
                    "amount": advance,
                    "paid_on": ctx.today,
                    "method": advance_method,
                    "notes": "avans",
                },
            )
        project = await load(conn, ctx, row["id"])
        conflicts = await _conflicts(conn, ctx, project)
    return {
        "project": project,
        "client_created": created,
        "payment_id": payment["id"] if payment else None,
        "conflicts": conflicts,
    }


async def update_project(
    ctx: Ctx, project_id: int, changes: dict, *, expected: str | None = None
) -> dict:
    await records.update(ctx, "project", project_id, changes, expected=expected)
    async with ctx.db.read() as conn:
        project = await load(conn, ctx, project_id)
        conflicts = await _conflicts(conn, ctx, project) if "shoot_date" in changes else []
    return {"project": project, "conflicts": conflicts}


async def _log_status(
    conn: Connection, ctx: Ctx, project_id: int, old: str | None, new: str, changed_on: str
) -> int:
    return await crud.insert(
        conn,
        "project_status_history",
        ctx.user_id,
        {
            "project_id": project_id,
            "from_status": old,
            "to_status": new,
            "changed_on": changed_on,
            "created_at": ctx.stamp,
        },
    )


async def set_project_status(
    ctx: Ctx, project_id: int, status: str, *, changed_on: str | date | None = None,
    expected: str | None = None,
) -> dict:
    """changed_on: "kecha topshirdim" kabi holatlar uchun, default bugun."""
    status = fields.one_of(fields.PROJECT_STATUSES)(status, ctx)
    changed = fields.past_day(changed_on or ctx.today, ctx)
    async with ctx.transaction() as conn:
        project = await load(conn, ctx, project_id)
        records.ensure_fresh(project, expected)
        if project["status"] != status:
            await crud.update(conn, "projects", ctx.user_id, project_id, {"status": status})
            history_id = await _log_status(conn, ctx, project_id, project["status"], status, changed)
            await audit.log(
                conn, ctx, "holati o'zgardi", "project", project_id, {"eski": project["status"], "yangi": status},
                before={"status": project["status"]}, history_id=history_id,
            )
        return await load(conn, ctx, project_id)


async def find_projects(
    ctx: Ctx,
    query: str | None = None,
    *,
    client_id: int | None = None,
    status: str | None = None,
    type: str | None = None,
    active_only: bool = False,
) -> list[dict]:
    if status is not None:
        status = fields.one_of(fields.PROJECT_STATUSES)(status, ctx)
    if type is not None:
        type = fields.one_of(fields.PROJECT_TYPES)(type, ctx)
    async with ctx.db.read() as conn:
        rows = await queries.list_projects(
            conn, ctx.user_id, client_id=client_id, status=status, type=type
        )
    return [
        present(r)
        for r in rows
        if not (active_only and r["status"] in CLOSED)
        and (not query or matches(query, r["client_name"], r["title"], r["type"], r["location"]))
    ]


async def get_project(ctx: Ctx, project_id: int) -> dict:
    """Loyiha to'liq: to'lovlar, harajatlar, fayllar, holat tarixi, qarz va foyda."""
    async with ctx.db.read() as conn:
        project = await load(conn, ctx, project_id)
        for key, table in (
            ("payments", "payments"),
            ("expenses", "expenses"),
            ("files", "file_records"),
            ("history", "project_status_history"),
        ):
            project[key] = await queries.project_rows(conn, table, ctx.user_id, project_id)
    return project


async def get_schedule(ctx: Ctx, start: str | date, end: str | date) -> list[dict]:
    """Davrdagi s'yomkalar sana va vaqt tartibida, bekor qilinganlarsiz."""
    start, end = fields.day(start), fields.day(end)
    if start > end:
        raise InvalidInput("Boshlanish sanasi tugash sanasidan keyin")
    async with ctx.db.read() as conn:
        rows = await queries.list_projects(conn, ctx.user_id, shoot_from=start, shoot_to=end)
    return [present(r) for r in rows if r["status"] != fields.CANCELLED]


async def get_deadlines(ctx: Ctx, within_days: int = 3) -> list[dict]:
    """Yaqin va o'tib ketgan deadline'lar. days_left manfiy bo'lsa muddat o'tgan."""
    limit = (ctx.today + timedelta(days=within_days)).isoformat()
    found = [
        {**p, "days_left": (date.fromisoformat(p["deadline"]) - ctx.today).days}
        for p in await find_projects(ctx, active_only=True)
        if p["deadline"] and p["deadline"] <= limit
    ]
    return sorted(found, key=lambda p: p["days_left"])
