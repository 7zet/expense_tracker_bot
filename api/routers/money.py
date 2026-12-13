"""Moliya, hisobot va eksport."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from agent.types import Attachment
from api.deps import CtxDep, CursorQuery, LimitQuery, OnceDep, StateDep, decode_cursor, encode_cursor, heavy
from api.schemas import (
    DebtMessageIn,
    Debts,
    Expense,
    ExpenseCategory,
    ExpenseIn,
    ExpensePatch,
    ExportIn,
    MoneyKind,
    MoneyPage,
    Ok,
    Payment,
    PaymentIn,
    PaymentPatch,
    PaymentSaved,
    Report,
    TextOut,
)
from bot.sending import send_attachment, send_text
from reports.build import csv_file, excel_file, json_file
from services import finance, records

router = APIRouter(tags=["finance"])

BUILDERS = {"xlsx": excel_file, "csv": csv_file, "json": json_file}


@router.get("/finance/records", response_model=MoneyPage)
async def list_records(
    ctx: CtxDep, kind: MoneyKind | None = None,
    start: Annotated[str | None, Query(alias="from")] = None,
    end: Annotated[str | None, Query(alias="to")] = None,
    category: ExpenseCategory | None = None, project_id: int | None = None, client_id: int | None = None,
    cursor: CursorQuery = None, limit: LimitQuery = 50,
):
    data = await finance.list_records(
        ctx, kind=kind, start=start, end=end, category=category, project_id=project_id, client_id=client_id,
        after=decode_cursor(cursor, str, str, str, int), limit=limit,
    )
    return {**data, "next_cursor": encode_cursor(data["next"])}


@router.post("/finance/payments", response_model=PaymentSaved, status_code=201)
async def create_payment(body: PaymentIn, once: OnceDep):
    return await once(lambda ctx: finance.add_payment(ctx, **body.model_dump()))


@router.patch("/finance/payments/{payment_id}", response_model=Payment)
async def update_payment(payment_id: int, body: PaymentPatch, ctx: CtxDep):
    return await records.update(ctx, "payment", payment_id, body.changes(), expected=body.updated_at)


@router.post("/finance/expenses", response_model=Expense, status_code=201)
async def create_expense(body: ExpenseIn, once: OnceDep):
    return await once(lambda ctx: finance.add_expense(ctx, **body.model_dump()))


@router.patch("/finance/expenses/{expense_id}", response_model=Expense)
async def update_expense(expense_id: int, body: ExpensePatch, ctx: CtxDep):
    return await records.update(ctx, "expense", expense_id, body.changes(), expected=body.updated_at)


@router.get("/finance/debts", response_model=Debts)
async def debts(ctx: CtxDep):
    return await finance.get_debts(ctx)


@router.post("/finance/debts/{project_id}/message", response_model=TextOut, dependencies=[Depends(heavy)])
async def debt_message(project_id: int, body: DebtMessageIn, ctx: CtxDep, state: StateDep):
    text = await finance.draft_debt_message(ctx, project_id)
    if body.send:
        await send_text(state.bot, ctx.user_id, text)
    return {"text": text}


@router.get("/reports", response_model=Report, tags=["reports"])
async def report(ctx: CtxDep, start: Annotated[str, Query(alias="from")], end: Annotated[str, Query(alias="to")]):
    return await finance.get_report(ctx, start, end)


@router.post("/export", response_model=Ok, tags=["export"], dependencies=[Depends(heavy)])
async def export(body: ExportIn, ctx: CtxDep, state: StateDep):
    """Fayl bot chatiga yuboriladi: Telegram ichidagi brauzer fayl yuklab olishni har doim ham bilmaydi."""
    data = await BUILDERS[body.format](ctx)
    name = f"videograf_{ctx.today.isoformat()}.{body.format}"
    await send_attachment(state.bot, ctx.user_id, Attachment(name, data))
    return Ok()
