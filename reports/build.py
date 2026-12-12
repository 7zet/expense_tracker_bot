"""Fayllarni servis ma'lumotlaridan yig'ish. Chizish va yozish alohida thread'da,
shunda bot boshqa foydalanuvchilarga javob berishdan to'xtamaydi."""

import asyncio
from datetime import date

from services import export, finance
from services.context import Ctx

DAILY_LIMIT = 62  # bundan uzun davr oylar bo'yicha chiziladi


async def report_chart(ctx: Ctx, start: str | date, end: str | date) -> bytes | None:
    """PNG yoki davrda pul harakati bo'lmasa None."""
    from reports.charts import draw_report  # matplotlib og'ir, faqat kerak bo'lganda yuklanadi

    summary = await finance.get_summary(ctx, start, end)
    if not summary["income"] and not summary["expense"]:
        return None
    days = (date.fromisoformat(summary["end"]) - date.fromisoformat(summary["start"])).days + 1
    monthly = days > DAILY_LIMIT
    flow = await finance.get_cash_flow(ctx, start, end, by="month" if monthly else "day")
    return await asyncio.to_thread(draw_report, flow, summary, monthly=monthly)


async def excel_file(ctx: Ctx) -> bytes:
    from reports.excel import build_workbook

    return await asyncio.to_thread(build_workbook, await export.get_export_data(ctx))
