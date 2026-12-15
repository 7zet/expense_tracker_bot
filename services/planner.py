"""Shablonlar, vazifalar va eslatmalar."""

import re
from datetime import date, datetime, timedelta

from db import crud, queries
from services import audit, fields, projects, records
from services.context import Ctx
from services.errors import NotFound
from services.text import human_date, matches, money, name_key

# --- shablonlar ---


async def save_template(ctx: Ctx, name: str, body: str) -> dict:
    """Shu nomli shablon bo'lsa matnini yangilaydi (created=False)."""
    data = fields.clean(ctx, "template", {"name": name, "body": body})
    async with ctx.transaction() as conn:
        old = await queries.get_template(conn, ctx.user_id, name_key(data["name"]))
        if old is None:
            return {**await records.insert(conn, ctx, "template", data), "created": True}
        await crud.update(conn, "templates", ctx.user_id, old["id"], {"body": data["body"]})
        await audit.log(
            conn, ctx, "o'zgartirildi", "template", old["id"], {"body": data["body"]}, before={"body": old["body"]}
        )
        return {**await records.require(conn, ctx, "template", old["id"]), "created": False}


async def list_templates(ctx: Ctx) -> list[dict]:
    async with ctx.db.read() as conn:
        return await crud.list_rows(conn, "templates", ctx.user_id)


async def get_template(ctx: Ctx, name: str, *, project_id: int | None = None) -> dict:
    """missing: to'ldirib bo'lmagan o'zgaruvchilar (matnda o'z holicha qoladi)."""
    async with ctx.db.read() as conn:
        row = await queries.get_template(conn, ctx.user_id, name_key(name))
        if row is None:
            found = [
                t
                for t in await crud.list_rows(conn, "templates", ctx.user_id)
                if matches(name, t["name"])
            ]
            if len(found) != 1:
                raise NotFound(f"\"{name}\" nomli shablon topilmadi")
            row = found[0]
        values: dict[str, str | None] = {}
        if project_id is not None:
            p = await projects.load(conn, ctx, project_id)
            values = {
                "mijoz": p["client_name"],
                "sana": human_date(p["shoot_date"], year=True) if p["shoot_date"] else None,
                "summa": money(p["price"]) if p["price"] is not None else None,
                "qarz": money(p["debt"]),
            }
    missing: list[str] = []

    def fill(match: re.Match) -> str:
        value = values.get(match[1])
        if value is None:
            if match[1] not in missing:
                missing.append(match[1])
            return match[0]
        return value

    text = re.sub(r"\{(mijoz|sana|summa|qarz)\}", fill, row["body"])
    return {"id": row["id"], "name": row["name"], "text": text, "missing": missing}


# --- vazifalar ---


async def add_task(
    ctx: Ctx, title: str, *, due_date: str | date | None = None, due_time: str | None = None,
    project_id: int | None = None,
) -> dict:
    return await records.add(
        ctx, "task", {"title": title, "due_date": due_date, "due_time": due_time, "project_id": project_id}
    )


async def complete_task(ctx: Ctx, task_id: int, *, done: bool = True) -> dict:
    async with ctx.transaction() as conn:
        task = await records.require(conn, ctx, "task", task_id)
        if bool(task["done_at"]) != done:
            await crud.update(
                conn, "tasks", ctx.user_id, task_id, {"done_at": ctx.stamp if done else None}
            )
            await audit.log(
                conn, ctx, "bajarildi" if done else "qayta ochildi", "task", task_id,
                before={"done_at": task["done_at"]},
            )
        return await records.require(conn, ctx, "task", task_id)


async def list_tasks(
    ctx: Ctx, *, include_done: bool = False, due_until: str | date | None = None
) -> list[dict]:
    """Muddati yaqini birinchi. due_until muddati o'tganlarni ham qaytaradi."""
    until = fields.day(due_until) if due_until else None
    async with ctx.db.read() as conn:
        rows = await crud.list_rows(conn, "tasks", ctx.user_id)
    found = [
        t
        for t in rows
        if (include_done or not t["done_at"])
        and (until is None or (t["due_date"] and t["due_date"] <= until))
    ]
    return sorted(found, key=lambda t: (t["due_date"] or "9999", t["due_time"] or "99", t["id"]))


# --- eslatmalar ---


def _local(ctx: Ctx, row: dict) -> dict:
    moment = datetime.fromisoformat(row["remind_at"]).astimezone(ctx.tz)
    return {"id": row["id"], "text": row["text"], "remind_at": moment.strftime("%Y-%m-%d %H:%M")}


async def set_reminder(ctx: Ctx, text: str, remind_at: str) -> dict:
    """remind_at: foydalanuvchi zonasida 'YYYY-MM-DD HH:MM'."""
    return _local(ctx, await records.add(ctx, "reminder", {"text": text, "remind_at": remind_at}))


async def list_reminders(ctx: Ctx) -> list[dict]:
    async with ctx.db.read() as conn:
        return [_local(ctx, r) for r in await queries.pending_reminders(conn, ctx.user_id)]


async def cancel_reminder(ctx: Ctx, reminder_id: int) -> dict:
    async with ctx.transaction() as conn:
        row = await records.require(conn, ctx, "reminder", reminder_id)
        if row["sent_at"]:
            raise NotFound(f"Eslatma #{reminder_id} allaqachon yuborilgan")
        await crud.delete(conn, "reminders", ctx.user_id, reminder_id)
        await audit.log(conn, ctx, "o'chirildi", "reminder", reminder_id, {"tavsif": row["text"]}, before=row)
    return _local(ctx, row)


async def get_user_due_reminders(ctx: Ctx) -> list[dict]:
    """Vaqti kelgan, hali yuborilmaganlar. late: 5 daqiqadan ko'p kechikkan (bot o'chib turgan)."""
    async with ctx.db.read() as conn:
        rows = await queries.due_reminders(conn, ctx.user_id, ctx.stamp)
    return [
        {**_local(ctx, r), "late": ctx.now - datetime.fromisoformat(r["remind_at"]) > timedelta(minutes=5)}
        for r in rows
    ]


async def mark_reminder_sent(ctx: Ctx, reminder_id: int) -> None:
    async with ctx.transaction() as conn:
        await crud.update(conn, "reminders", ctx.user_id, reminder_id, {"sent_at": ctx.stamp})


async def snooze(ctx: Ctx, kind: str, record_id: int, *, delay: timedelta = timedelta(hours=1)) -> dict:
    """Vazifa yoki yuborilgan eslatmani birozdan keyin yana eslatadi. Tugma ikki marta bosilsa, eslatma bitta bo'ladi."""
    async with ctx.transaction() as conn:
        row = await records.require(conn, ctx, kind, record_id)
        text = row["title"] if kind == "task" else row["text"]
        for waiting in await queries.pending_reminders(conn, ctx.user_id):
            if waiting["text"] == text and datetime.fromisoformat(waiting["remind_at"]) <= ctx.now + delay:
                return _local(ctx, waiting)
        moment = (ctx.now + delay).astimezone(ctx.tz).isoformat(timespec="minutes")
        return _local(ctx, await records.insert(conn, ctx, "reminder", {"text": text, "remind_at": moment}))
