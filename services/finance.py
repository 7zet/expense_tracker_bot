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
    async with ctx.transaction() as conn:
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


DAILY_LIMIT = 62  # bundan uzun davr oylar bo'yicha chiziladi


def is_long(start: str, end: str) -> bool:
    return (date.fromisoformat(end) - date.fromisoformat(start)).days + 1 > DAILY_LIMIT


async def get_report(ctx: Ctx, start: str | date, end: str | date) -> dict:
    """Ilovadagi hisobot: botdagi bilan bir xil raqamlar va xuddi shu uzunlikdagi oldingi davr."""
    start, end = _period(start, end)
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if last - first > timedelta(days=366 * 5):
        raise InvalidInput("Davr 5 yildan oshmasin")
    before = first - timedelta(days=1)
    by = "month" if is_long(start, end) else "day"
    async with ctx.db.read() as conn:
        by_project = await queries.by_project(conn, ctx.user_id, start, end)
    return {
        "current": await get_summary(ctx, start, end),
        "previous": await get_summary(ctx, before - (last - first), before),
        "by": by,
        "flow": await get_cash_flow(ctx, start, end, by=by),
        "by_project": by_project,
        "delivered": sum(
            1 for p in await projects.find_projects(ctx) if p["delivered_on"] and start <= p["delivered_on"] <= end
        ),
    }


async def list_records(
    ctx: Ctx, *, kind: str | None = None, start: str | None = None, end: str | None = None,
    category: str | None = None, project_id: int | None = None, client_id: int | None = None,
    after: tuple | None = None, limit: int = 50,
) -> dict:
    """Kirim va chiqim bitta ro'yxatda, yangisi birinchi. next: keyingi sahifa boshlanadigan joy."""
    if kind not in (None, "payment", "expense"):
        raise InvalidInput("Tur payment yoki expense bo'lishi kerak")
    if category is not None:
        category = fields.one_of(fields.EXPENSE_CATEGORIES)(category, ctx)
    filters = {
        "kind": kind, "start": start and fields.day(start), "end": end and fields.day(end),
        "category": category, "project_id": project_id, "client_id": client_id,
    }
    async with ctx.db.read() as conn:
        rows, sums = await queries.money_page(conn, ctx.user_id, filters, after, limit + 1)
    page = rows[:limit]
    last = page[-1] if len(rows) > limit else None
    return {
        "items": page, **sums,
        "next": (last["day"], last["created_at"], last["kind"], last["id"]) if last else None,
    }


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
