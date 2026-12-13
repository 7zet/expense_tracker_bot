"""Fayllarni servis ma'lumotlaridan yig'ish. Chizish va yozish alohida thread'da,
shunda bot boshqa foydalanuvchilarga javob berishdan to'xtamaydi."""

import asyncio
import csv
import io
import json
from datetime import date

from services import export, finance
from services.context import Ctx


async def report_chart(ctx: Ctx, start: str | date, end: str | date) -> bytes | None:
    """PNG yoki davrda pul harakati bo'lmasa None."""
    from reports.charts import draw_report  # matplotlib og'ir, faqat kerak bo'lganda yuklanadi

    summary = await finance.get_summary(ctx, start, end)
    if not summary["income"] and not summary["expense"]:
        return None
    monthly = finance.is_long(summary["start"], summary["end"])
    flow = await finance.get_cash_flow(ctx, start, end, by="month" if monthly else "day")
    return await asyncio.to_thread(draw_report, flow, summary, monthly=monthly)


async def excel_file(ctx: Ctx) -> bytes:
    from reports.excel import build_workbook

    return await asyncio.to_thread(build_workbook, await export.get_export_data(ctx))


async def json_file(ctx: Ctx) -> bytes:
    """Foydalanuvchining barcha yozuvlari."""
    data = await export.get_full_export(ctx)
    return json.dumps(data, ensure_ascii=False, indent=1).encode()


def _cell(value: object) -> object:
    """Jadval dasturi "=..." kabi matnni formula deb bajarib yubormasin."""
    return f"'{value}" if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")) else value


async def csv_file(ctx: Ctx) -> bytes:
    """Barcha kirim va chiqim bitta jadvalda, sana tartibida."""
    data = await export.get_export_data(ctx)
    rows = [
        (p["paid_on"], "kirim", p["amount"], "", p["client_name"], p["project_title"], p["method"], p["notes"])
        for p in data["payments"]
    ] + [
        (e["spent_on"], "chiqim", e["amount"], e["category"], e["client_name"], e["project_title"], "", e["description"])
        for e in data["expenses"]
    ]
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(("Sana", "Tur", "Summa", "Kategoriya", "Mijoz", "Loyiha", "To'lov usuli", "Izoh"))
    writer.writerows([_cell(v) for v in row] for row in sorted(rows, key=lambda r: r[0]))
    return buffer.getvalue().encode("utf-8-sig")  # BOM: Excel o'zbekcha harflarni to'g'ri ochadi
