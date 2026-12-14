"""Texnika ro'yxati, ijara va s'yomka oldi tayyorgarligi."""

from typing import Any

from agent.types import Run, Tool
from modules.base import DATE, Module, call, enum, i, nullable, obj, s
from services import assets, fields, records

EQUIPMENT_FIELDS = {
    "serial": s("Seriya raqami"),
    "price": i("Sotib olingan narxi, so'm"),
    "holder": s("Kimda yoki kimdan olingan"),
    "return_date": s(f"Ijara qaytariladigan sana, {DATE}"),
    "notes": s("Izoh"),
}


async def _update_equipment(run: Run, equipment_id: int, **changes: Any) -> dict:
    return await records.update(run.ctx, "equipment", equipment_id, changes)


TOOLS: tuple[Tool, ...] = (
    Tool(
        "get_shoot_checklist",
        "S'yomka oldi ro'yxati: o'sha kungi s'yomkalar, qo'ldagi texnika va tayyorgarlik punktlari.",
        obj(day=s(f"S'yomka kuni, {DATE}. Berilmasa ertaga")),
        call(assets.get_shoot_checklist),
    ),
    Tool(
        "add_equipment",
        "Texnikani ro'yxatga qo'shadi. Bu harajat yozmaydi: foydalanuvchi hozir sotib olganini aytsa, "
        "add_expense ni ham chaqir.",
        obj(
            ("name", "category"),
            name=s("Nomi, masalan Sony A7 IV"),
            category=enum("Toifasi", fields.EQUIPMENT_CATEGORIES),
            status=enum("Holati, default mavjud", fields.EQUIPMENT_STATUSES),
            **EQUIPMENT_FIELDS,
        ),
        call(assets.add_equipment),
        "texnika",
    ),
    Tool(
        "update_equipment",
        "Texnika ma'lumoti yoki holatini o'zgartiradi: ijaraga berildi, qaytdi, ta'mirda. Holat mavjud "
        "bo'lsa, holder va return_date o'zi tozalanadi. null maydonni tozalaydi.",
        obj(
            ("equipment_id",),
            equipment_id=i("Texnika ID'si (list_equipment dan)"),
            name=s("Nomi"),
            category=enum("Toifasi", fields.EQUIPMENT_CATEGORIES),
            status=enum("Holati", fields.EQUIPMENT_STATUSES),
            **{k: nullable(v) for k, v in EQUIPMENT_FIELDS.items()},
        ),
        _update_equipment,
        "texnika o'zgarishi",
    ),
    Tool(
        "list_equipment",
        "Texnika ro'yxati: kimda, qachon qaytadi. Filtrlarsiz hammasini qaytaradi.",
        obj(
            query=s("Nomi, seriyasi yoki kimdaligidan so'z"),
            status=enum("Holat bo'yicha", fields.EQUIPMENT_STATUSES),
            category=enum("Toifa bo'yicha", fields.EQUIPMENT_CATEGORIES),
        ),
        call(assets.list_equipment),
    ),
)

MODULE = Module("equipment", TOOLS, commands=("texnika",), jobs=("checklist",), rare=True)
