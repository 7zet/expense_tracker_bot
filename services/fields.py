"""Yozuv turlari va ularning maydonlari: tekshiruv qoidalari yagona joyda."""

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

from services.context import Ctx, utc_iso
from services.errors import InvalidInput
from services.text import normalize

PROJECT_TYPES = ("to'y", "reklama", "klip", "tug'ilgan kun", "korporativ", "boshqa")
NEW, DELIVERED, CANCELLED = "yangi", "topshirildi", "bekor qilindi"
PROJECT_STATUSES = (
    NEW, "s'yomka kutilmoqda", "montajda", "mijoz ko'ryapti", "tuzatish", DELIVERED, CANCELLED,
)
EXPENSE_CATEGORIES = (
    "transport", "texnika", "ijara", "ovqat", "reklama", "aloqa", "obuna/dastur", "boshqa",
)
PAYMENT_METHODS = ("naqd", "karta", "o'tkazma")
EQUIPMENT_CATEGORIES = (
    "kamera", "linza", "dron", "stabilizator", "mikrofon", "yorug'lik", "batareya",
    "xotira karta", "boshqa",
)
AVAILABLE, RENTED_OUT, RENTED_IN, IN_REPAIR = (
    "mavjud", "ijaraga berilgan", "ijaraga olingan", "ta'mirda",
)
EQUIPMENT_STATUSES = (AVAILABLE, RENTED_OUT, RENTED_IN, IN_REPAIR)

MAX_MONEY = 1_000_000_000_000


# --- tekshiruvchilar: (qiymat, ctx) -> bazaga yoziladigan qiymat ---


def text(limit: int = 500) -> Callable[[Any, Ctx], str]:
    def check(value: Any, _: Ctx) -> str:
        if not isinstance(value, str) or not value.strip():
            raise InvalidInput("matn bo'sh bo'lmasligi kerak")
        if len(value.strip()) > limit:
            raise InvalidInput(f"matn {limit} belgidan oshmasin")
        return value.strip()

    return check


def money(minimum: int = 1) -> Callable[[Any, Ctx], int]:
    def check(value: Any, _: Ctx) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise InvalidInput("summa so'mda, butun son bo'lishi kerak")
        if not minimum <= value <= MAX_MONEY:
            raise InvalidInput(f"summa {minimum} va {MAX_MONEY} orasida bo'lishi kerak")
        return value

    return check


def one_of(options: tuple[str, ...]) -> Callable[[Any, Ctx], str]:
    lookup = {normalize(option): option for option in options}

    def check(value: Any, _: Ctx) -> str:
        found = lookup.get(normalize(value)) if isinstance(value, str) else None
        if found is None:
            raise InvalidInput(f"quyidagilardan biri bo'lishi kerak: {', '.join(options)}")
        return found

    return check


def day(value: Any, _: Ctx | None = None) -> str:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value.isoformat()
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        raise InvalidInput("sana YYYY-MM-DD ko'rinishida bo'lishi kerak") from None


def past_day(value: Any, ctx: Ctx) -> str:
    result = day(value)
    if result > ctx.today.isoformat():
        raise InvalidInput("sana kelajakda bo'lishi mumkin emas")
    return result


def clock(value: Any, _: Ctx | None = None) -> str:
    try:
        if not re.fullmatch(r"\d{1,2}:\d{2}", value):
            raise ValueError
        hour, minute = map(int, value.split(":"))
        return time(hour, minute).strftime("%H:%M")
    except (TypeError, ValueError):
        raise InvalidInput("vaqt HH:MM ko'rinishida bo'lishi kerak") from None


def flag(value: Any, _: Ctx | None = None) -> int:
    if not isinstance(value, bool):
        raise InvalidInput("qiymat true yoki false bo'lishi kerak")
    return int(value)


def gigabytes(value: Any, _: Ctx) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise InvalidInput("hajm son bo'lishi kerak (GB)")
    if not (math.isfinite(value) and value > 0):
        raise InvalidInput("hajm noldan katta bo'lishi kerak")
    return float(value)


def reference(value: Any, _: Ctx) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidInput("ID butun son bo'lishi kerak")
    return value


def future_moment(value: Any, ctx: Ctx) -> str:
    """Foydalanuvchi zonasidagi 'YYYY-MM-DD HH:MM' -> UTC."""
    try:
        moment = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise InvalidInput("vaqt 'YYYY-MM-DD HH:MM' ko'rinishida bo'lishi kerak") from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=ctx.tz)
    if moment <= ctx.now:
        raise InvalidInput("bu vaqt allaqachon o'tib ketgan")
    return utc_iso(moment)


@dataclass(frozen=True)
class Field:
    check: Callable[[Any, Ctx], Any]
    required: bool = False  # majburiy maydonni bo'shatib ham bo'lmaydi


@dataclass(frozen=True)
class Kind:
    table: str
    label: str
    fields: dict[str, Field]


KINDS: dict[str, Kind] = {
    "client": Kind("clients", "Mijoz", {
        "name": Field(text(100), True),
        "phone": Field(text(50)),
        "notes": Field(text(2000)),
    }),
    "project": Kind("projects", "Loyiha", {
        "client_id": Field(reference, True),
        "title": Field(text(200), True),
        "type": Field(one_of(PROJECT_TYPES), True),
        "shoot_date": Field(day),
        "shoot_time": Field(clock),
        "location": Field(text(300)),
        "price": Field(money(0)),
        "deadline": Field(day),
        "notes": Field(text(2000)),
    }),
    "payment": Kind("payments", "To'lov", {
        "project_id": Field(reference, True),
        "amount": Field(money(), True),
        "paid_on": Field(past_day, True),
        "method": Field(one_of(PAYMENT_METHODS)),
        "notes": Field(text(500)),
    }),
    "expense": Kind("expenses", "Harajat", {
        "project_id": Field(reference),
        "amount": Field(money(), True),
        "category": Field(one_of(EXPENSE_CATEGORIES), True),
        "description": Field(text(500)),
        "spent_on": Field(past_day, True),
    }),
    "equipment": Kind("equipment", "Texnika", {
        "name": Field(text(200), True),
        "category": Field(one_of(EQUIPMENT_CATEGORIES), True),
        "serial": Field(text(100)),
        "price": Field(money()),
        "status": Field(one_of(EQUIPMENT_STATUSES), True),
        "holder": Field(text(200)),
        "return_date": Field(day),
        "notes": Field(text(1000)),
    }),
    "file": Kind("file_records", "Fayl", {
        "project_id": Field(reference, True),
        "disk": Field(text(100), True),
        "path": Field(text(500)),
        "size_gb": Field(gigabytes),
        "has_backup": Field(flag, True),
        "delete_after": Field(day),
    }),
    "template": Kind("templates", "Shablon", {
        "name": Field(text(100), True),
        "body": Field(text(10_000), True),
    }),
    "task": Kind("tasks", "Vazifa", {
        "project_id": Field(reference),
        "title": Field(text(300), True),
        "due_date": Field(day),
        "due_time": Field(clock),
    }),
    "reminder": Kind("reminders", "Eslatma", {
        "text": Field(text(1000), True),
        "remind_at": Field(future_moment, True),
    }),
}


def kind_of(name: str) -> Kind:
    if name not in KINDS:
        raise InvalidInput(f"Yozuv turi quyidagilardan biri bo'lishi kerak: {', '.join(KINDS)}")
    return KINDS[name]


def clean(ctx: Ctx, kind: str, values: dict, *, partial: bool = False) -> dict:
    """Tekshirilgan qiymatlar. partial=True: faqat berilgan maydonlar (tahrirlash)."""
    fields = kind_of(kind).fields
    if unknown := set(values) - set(fields):
        raise InvalidInput(f"Noma'lum maydon: {', '.join(sorted(unknown))}")
    result = {}
    for name, field in fields.items():
        if partial and name not in values:
            continue
        value = values.get(name)
        if value is None:
            if field.required:
                raise InvalidInput(f"{name}: bu maydon majburiy")
            result[name] = None
            continue
        try:
            result[name] = field.check(value, ctx)
        except InvalidInput as error:
            raise InvalidInput(f"{name}: {error}") from None
    return result
