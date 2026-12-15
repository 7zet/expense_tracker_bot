"""Avtomatik xabarlar hisobi: nima, kimga, qachon yuborilgan. Takror yuborishning oldini oladi."""

from datetime import datetime, time, timedelta

from db import queries
from services import assets, finance, planner, projects
from services.context import Ctx

DEBT_AFTER_DAYS = 7
TASK_AT = "10:00"  # soati aytilmagan vazifa uchun qo'ng'iroq vaqti
# Bir soat zaxira: yuborish vaqti sekundlarga siljisa, haftalik eslatma bir kunga kechikmasin
WEEKLY = timedelta(days=7) - timedelta(hours=1)


async def was_sent(ctx: Ctx, key: str, *, cooldown: timedelta | None = None) -> bool:
    """cooldown berilsa, undan eski yuborilganlar hisobga olinmaydi."""
    async with ctx.db.read() as conn:
        sent_at = await queries.get_notification(conn, ctx.user_id, key)
    if sent_at is None:
        return False
    return cooldown is None or ctx.now - datetime.fromisoformat(sent_at) < cooldown


async def mark_sent(ctx: Ctx, *keys: str) -> None:
    async with ctx.transaction() as conn:
        for key in keys:
            await queries.save_notification(conn, ctx.user_id, key, ctx.stamp)


def _stage(days_left: int, steps: tuple[int, ...]) -> str | None:
    """Faqat belgilangan kunlarda va muddat o'tganda eslatiladi."""
    if days_left < 0:
        return "otgan"
    return str(days_left) if days_left in steps else None


async def get_due_tasks(ctx: Ctx, *, untimed: bool) -> list[dict]:
    """Bugun vaqti kelgan va hali aytilmagan vazifalar. Aytilgach, mark_sent(task_key) qilinadi.
    untimed: soati yo'q vazifalar ham, TASK_AT da. O'sha paytdan keyin qo'shilgan vazifa kirmaydi:
    odam uni hozirgina o'zi yozgan. Bot o'chib turgan bo'lsa, bir soatgacha kechikadi."""
    found = []
    for task in await planner.list_tasks(ctx, due_until=ctx.today):
        clock = task["due_time"] or (TASK_AT if untimed else None)
        if task["due_date"] != ctx.today.isoformat() or clock is None:
            continue
        moment = datetime.combine(ctx.today, time.fromisoformat(clock), ctx.tz)
        fresh = datetime.fromisoformat(task["created_at"]) <= moment <= ctx.now < moment + timedelta(hours=1)
        if fresh and not await was_sent(ctx, task_key(task)):
            found.append(task)
    return found


def task_key(task: dict) -> str:
    """Muddat ko'chirilsa, yangidan aytiladi."""
    return f"task:{task['id']}:{task['due_date']}:{task['due_time'] or ''}"


async def get_alerts(ctx: Ctx, *, only_debts: bool) -> dict:
    """Hali eslatilmagan narsalar. keys: yuborilgandan keyin mark_sent ga beriladi."""
    result: dict = {"debts": [], "deadlines": [], "returns": [], "to_delete": [], "no_backup": [], "keys": []}

    async def collect(group: str, item: dict, key: str, cooldown: timedelta | None = None) -> None:
        if not await was_sent(ctx, key, cooldown=cooldown):
            result[group].append(item)
            result["keys"].append(key)

    for debt in (await finance.get_debts(ctx))["debts"] if ctx.has("finance") else []:
        days = debt["days_since_delivery"]
        if days is not None and days >= DEBT_AFTER_DAYS:
            await collect("debts", debt, f"debt:{debt['project_id']}", WEEKLY)
    if only_debts:
        return result
    # Sana kalitga kiradi: muddat o'zgartirilsa, eslatma yangidan ishlaydi
    for p in await projects.get_deadlines(ctx):
        if stage := _stage(p["days_left"], (3, 1)):
            await collect("deadlines", p, f"deadline:{p['id']}:{p['deadline']}:{stage}")
    for e in await assets.get_equipment_returns(ctx) if ctx.has("equipment") else []:
        if stage := _stage(e["days_left"], (1, 0)):
            await collect("returns", e, f"return:{e['id']}:{e['return_date']}:{stage}")
    if not ctx.has("files"):
        return result
    files = await assets.get_file_alerts(ctx)
    for f in files["to_delete"]:
        await collect("to_delete", f, f"file:{f['id']}:{f['delete_after']}")
    for f in files["no_backup"]:
        await collect("no_backup", f, f"backup:{f['id']}", WEEKLY)
    return result
