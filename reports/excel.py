"""Barcha ma'lumotlarni Excel faylga chiqarish."""

import re
from dataclasses import dataclass
from datetime import date
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

MONEY, DATE, TEXT, NUMBER, FLAG = "money", "date", "text", "number", "flag"
FORMATS = {MONEY: "#,##0", DATE: "DD.MM.YYYY"}
MAX_WIDTH = 50
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


@dataclass(frozen=True)
class Column:
    title: str
    key: str
    kind: str = TEXT


ID = Column("ID", "id", NUMBER)
PROJECT = (Column("Loyiha", "project_title"), Column("Mijoz", "client_name"))
SHEETS: dict[str, tuple[str, tuple[Column, ...]]] = {
    "projects": ("Loyihalar", (
        ID, Column("Nomi", "title"), Column("Mijoz", "client_name"), Column("Telefon", "client_phone"),
        Column("Turi", "type"), Column("Holati", "status"), Column("S'yomka sanasi", "shoot_date", DATE),
        Column("Vaqti", "shoot_time"), Column("Joyi", "location"), Column("Narxi", "price", MONEY),
        Column("To'langan", "paid", MONEY), Column("Qarz", "debt", MONEY), Column("Harajat", "spent", MONEY),
        Column("Sof foyda", "profit", MONEY), Column("Deadline", "deadline", DATE),
        Column("Topshirilgan", "delivered_on", DATE), Column("Izoh", "notes"),
    )),
    "payments": ("To'lovlar", (
        ID, Column("Sana", "paid_on", DATE), *PROJECT, Column("Summa", "amount", MONEY),
        Column("Usuli", "method"), Column("Izoh", "notes"),
    )),
    "expenses": ("Harajatlar", (
        ID, Column("Sana", "spent_on", DATE), Column("Toifa", "category"), Column("Tavsif", "description"),
        Column("Summa", "amount", MONEY), *PROJECT,
    )),
    "debts": ("Qarzlar", (
        Column("Mijoz", "client_name"), Column("Telefon", "client_phone"), Column("Loyiha", "title"),
        Column("Narxi", "price", MONEY), Column("To'langan", "paid", MONEY), Column("Qarz", "debt", MONEY),
        Column("Holati", "status"), Column("Topshirilganiga (kun)", "days_since_delivery", NUMBER),
    )),
    "equipment": ("Texnika", (
        ID, Column("Nomi", "name"), Column("Toifa", "category"), Column("Seriya raqami", "serial"),
        Column("Narxi", "price", MONEY), Column("Holati", "status"), Column("Kimda", "holder"),
        Column("Qaytarish sanasi", "return_date", DATE), Column("Izoh", "notes"),
    )),
    "files": ("Fayllar", (
        ID, *PROJECT, Column("Disk", "disk"), Column("Papka", "path"), Column("Hajmi (GB)", "size_gb", NUMBER),
        Column("Zaxira nusxa", "has_backup", FLAG), Column("O'chirish mumkin", "delete_after", DATE),
    )),
}


def _value(raw: Any, kind: str) -> Any:
    if raw is None:
        return None
    if kind == DATE:
        return date.fromisoformat(raw)
    if kind == FLAG:
        return "ha" if raw else "yo'q"
    if kind == TEXT:
        return _CONTROL.sub("", str(raw))
    return raw


def _width(value: Any, kind: str) -> int:
    if value is None:
        return 0
    if kind == DATE:
        return 10
    if kind == MONEY:
        return len(f"{value:,}")
    return max(map(len, str(value).split("\n")))


def build_workbook(data: dict[str, list[dict]]) -> bytes:
    book = Workbook()
    book.remove(book.active)
    for key, (title, columns) in SHEETS.items():
        sheet = book.create_sheet(title)
        for c, column in enumerate(columns, 1):
            header = sheet.cell(1, c, column.title)
            header.font = Font(bold=True)
            width = len(column.title) + 3  # filtr belgisi uchun joy
            for r, row in enumerate(data[key], 2):
                value = _value(row[column.key], column.kind)
                cell = sheet.cell(r, c, value)
                if column.kind == TEXT and value is not None:
                    # "=..." bilan boshlangan izoh formula bo'lib ishlab ketmasin
                    cell.data_type = "s"
                    cell.alignment = Alignment(vertical="top", wrap_text=len(value) > MAX_WIDTH)
                elif column.kind in FORMATS:
                    cell.number_format = FORMATS[column.kind]
                width = max(width, _width(value, column.kind) + 2)
            sheet.column_dimensions[get_column_letter(c)].width = min(width, MAX_WIDTH)
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()
