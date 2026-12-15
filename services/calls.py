"""Eslatma uchun Telegram qo'ng'irog'i: kimga, qachon va nima deyiladi. Qo'ng'iroqning o'zini calls/ jarayoni
qiladi, navbat bitta: jobs jadvalidagi kind='call'. Yozma xabar har doim oldin boradi, qo'ng'iroq uni to'ldiradi."""

from datetime import datetime, timedelta

from db import crud, queries
from db.database import Database
from services import jobs
from services.context import Ctx

KIND = "call"
RINGS = 2  # javob bo'lmasa jami necha marta
AGAIN = timedelta(minutes=5)
LIFE = timedelta(minutes=30)  # shundan keyin qo'ng'iroqning ma'nosi yo'q
QUIET_FROM, QUIET_TO = "22:00", "08:00"
ONLINE = timedelta(minutes=3)


def is_quiet(ctx: Ctx) -> bool:
    clock = ctx.now.astimezone(ctx.tz).strftime("%H:%M")
    return clock >= QUIET_FROM or clock < QUIET_TO


async def plan(ctx: Ctx, settings: dict, reason: str, key: str, items: list[tuple[str, int]]) -> bool:
    """reason: reminder, due, overdue yoki test. items: [("task", 5), ("reminder", 3)]. False: qo'ng'iroq bo'lmaydi."""
    if reason != "test" and (not settings["calls_enabled"] or is_quiet(ctx)):
        return False
    return await jobs.enqueue(
        ctx.db, user_id=ctx.user_id, kind=KIND, key=f"call:{key}", run_at=ctx.now, now=ctx.now,
        expires_at=ctx.now + LIFE, payload={"reason": reason, "items": items},
    )


async def plan_test(ctx: Ctx) -> bool:
    """False: shu daqiqada sinov allaqachon so'ralgan."""
    return await plan(ctx, {}, "test", f"test:{ctx.now:%Y-%m-%dT%H:%M}", [])


async def titles(ctx: Ctx, payload: dict) -> list[str]:
    """Hali dolzarb bo'lganlari: bajarilgan yoki o'chirilgan vazifa uchun bezovta qilinmaydi."""
    found = []
    async with ctx.db.read() as conn:
        for kind, record_id in payload["items"]:
            row = await crud.get(conn, "tasks" if kind == "task" else "reminders", ctx.user_id, record_id)
            if row and not row.get("done_at"):
                found.append(row["title"] if kind == "task" else row["text"])
    return found


async def release(ctx: Ctx, kind: str, record_id: int) -> None:
    """Odam tugmani bosdi: shu yozuv uchun qayta qo'ng'iroq kerak emas."""
    async with ctx.transaction() as conn:
        for job in await queries.waiting_calls(conn, ctx.user_id):
            items = [item for item in job["payload"]["items"] if item != [kind, record_id]]
            if len(items) == len(job["payload"]["items"]):
                continue
            if items:
                await queries.set_job_payload(conn, job["id"], {**job["payload"], "items": items})
            else:
                await queries.finish_job(conn, job["id"], "cancelled", ctx.now, "foydalanuvchi javob berdi")


# --- qo'ng'iroq qiladigan akkaunt ---


async def announce(db: Database, now: datetime, account: dict) -> None:
    async with db.read() as conn:
        await queries.save_state(conn, "caller", account, now)


async def caller(db: Database, now: datetime) -> dict | None:
    """Akkaunt ma'lumoti (id, name, username, online). None: hech qachon ulanmagan."""
    async with db.read() as conn:
        row = await queries.get_state(conn, "caller")
    return {**row["value"], "online": now - row["updated_at"] < ONLINE} if row else None
