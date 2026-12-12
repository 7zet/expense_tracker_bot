"""Harajat, to'lov, qarz va hisobotlar."""

from datetime import date, timedelta

from db import queries
from services import fields, projects, records
from services.context import Ctx
from services.errors import InvalidInput
from services.text import human_date, money


async def add_expense(
    ctx: Ctx,
    amount: int,
    category: str,
    *,
    description: str | None = None,
    spent_on: str | date | None = None,
    project_id: int | None = None,
) -> dict:
    return await records.add(
        ctx,
        "expense",
        {
            "amount": amount,
            "category": category,
            "description": description,
            "spent_on": spent_on or ctx.today,
            "project_id": project_id,
        },
    )


async def add_payment(
    ctx: Ctx,
    project_id: int,
    amount: int,
    *,
    paid_on: str | date | None = None,
    method: str | None = None,
    notes: str | None = None,
) -> dict:
    """overpaid: narxdan ortiq to'langan summa (xato yozilgan bo'lishi mumkin)."""
    async with ctx.db.transaction() as conn:
        payment = await records.insert(
            conn,
            ctx,
            "payment",
            {
                "project_id": project_id,
                "amount": amount,
                "paid_on": paid_on or ctx.today,
                "method": method,
                "notes": notes,
            },
        )
        project = await projects.load(conn, ctx, project_id)
    over = 0 if project["price"] is None else max(project["paid"] - project["price"], 0)
    return {"payment": payment, "project": project, "overpaid": over}


async def get_debts(ctx: Ctx) -> dict:
    """Qarzdorlar, eng kattasi birinchi. Bekor qilingan loyihalar kirmaydi."""
    debts = [
        {
            "project_id": p["id"],
            "title": p["title"],
            "client_id": p["client_id"],
            "client_name": p["client_name"],
            "client_phone": p["client_phone"],
            "price": p["price"],
            "paid": p["paid"],
            "debt": p["debt"],
            "status": p["status"],
            "days_since_delivery": (ctx.today - date.fromisoformat(p["delivered_on"])).days
            if p["delivered_on"]
            else None,
        }
        for p in await projects.find_projects(ctx)
        if p["debt"] > 0
    ]
    debts.sort(key=lambda d: (-d["debt"], d["project_id"]))
    return {"total": sum(d["debt"] for d in debts), "count": len(debts), "debts": debts}


async def draft_debt_message(ctx: Ctx, project_id: int) -> str:
    """Mijozga forward qilish uchun tayyor matn."""
    async with ctx.db.read() as conn:
        p = await projects.load(conn, ctx, project_id)
    if not p["debt"]:
        raise InvalidInput(f"\"{p['title']}\" bo'yicha qarz yo'q")
    about = f"\"{p['title']}\" loyihasi"
    if p["shoot_date"]:
        about += f" ({human_date(p['shoot_date'])})"
    paid = f" Shundan {money(p['paid'])} to'langan." if p["paid"] else ""
    return (
        f"Assalomu alaykum, {p['client_name']}! Yaxshimisiz?\n\n"
        f"{about} bo'yicha kelishilgan summa {money(p['price'])} edi.{paid} "
        f"Qolgan to'lov: {money(p['debt'])}.\n\n"
        "Qulay vaqtingizda o'tkazib bersangiz, xursand bo'lardim. Katta rahmat!"
    )


# --- hisobotlar (kirim pul tushgan sana bo'yicha) ---


def _period(start: str | date, end: str | date) -> tuple[str, str]:
    start, end = fields.day(start), fields.day(end)
    if start > end:
        raise InvalidInput("Boshlanish sanasi tugash sanasidan keyin")
    return start, end


async def get_summary(ctx: Ctx, start: str | date, end: str | date) -> dict:
    start, end = _period(start, end)
    async with ctx.db.read() as conn:
        args = (conn, ctx.user_id, start, end)
        totals = await queries.totals(*args)
        return {
            "start": start,
            "end": end,
            **totals,
            "net": totals["income"] - totals["expense"],
            "expenses_by_category": await queries.expenses_by_category(*args),
            "by_project_type": await queries.by_project_type(*args),
            "top_clients": await queries.top_clients(*args, 5),
        }


async def get_cash_flow(ctx: Ctx, start: str | date, end: str | date, *, by: str = "day") -> list[dict]:
    """Grafik uchun qator: harakatsiz kun/oylar ham nol bilan qaytadi."""
    if by not in ("day", "month"):
        raise InvalidInput("by: day yoki month")
    start, end = _period(start, end)
    monthly = by == "month"
    async with ctx.db.read() as conn:
        rows = await queries.cash_flow(conn, ctx.user_id, start, end, monthly=monthly)
    found = {r["period"]: r for r in rows}
    result, day, last = [], date.fromisoformat(start), date.fromisoformat(end)
    while day <= last:
        key = day.isoformat()[: 7 if monthly else 10]
        result.append(found.get(key, {"period": key, "income": 0, "expense": 0}))
        if monthly:
            day = (day.replace(day=1) + timedelta(days=32)).replace(day=1)
        else:
            day += timedelta(days=1)
    return result
