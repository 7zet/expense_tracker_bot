"""Asosiy qism: mijozlar, loyihalar, s'yomka kalendari, tuzatish va sozlamalar."""

from typing import Any

from agent.types import Confirmation, Run, Tool
from modules.base import DATE, PROJECT_ID, Module, b, call, enum, i, nullable, obj, s, stage
from services import clients, features, fields, projects, records, users
from services.pending import MONEY

PROJECT_FIELDS = {
    "shoot_date": s(f"S'yomka sanasi, {DATE}"),
    "shoot_time": s("S'yomka vaqti, HH:MM"),
    "location": s("S'yomka joyi"),
    "price": i("Kelishilgan to'liq narx, so'm"),
    "deadline": s(f"Topshirish muddati, {DATE}"),
    "notes": s("Izoh"),
}
EDITABLE = tuple(k for k in fields.KINDS if k not in ("project", "equipment"))
_EDITABLE_HELP = "; ".join(f"{k}: {', '.join(fields.KINDS[k].fields)}" for k in EDITABLE)


async def _create_project(
    run: Run, advance: int | None = None, advance_method: str | None = None, **values: Any
) -> dict:
    """Loyiha darhol saqlanadi, avans esa pul yozuvi: kartaga tushadi."""
    if advance is not None:  # noto'g'ri summa loyiha saqlangandan keyin chiqmasin
        fields.clean(run.ctx, "payment", {"amount": advance, "method": advance_method}, partial=True)
    result = await projects.create_project(run.ctx, **values)
    if advance is not None:
        result["avans"] = await stage(run, {"op": "add", "kind": "payment", "values": {
            "project_id": result["project"]["id"], "amount": advance, "paid_on": run.ctx.today.isoformat(),
            "method": advance_method, "notes": "avans",
        }})
    return result


async def _update_project(run: Run, project_id: int, **changes: Any) -> dict:
    return await projects.update_project(run.ctx, project_id, changes)


async def _update_record(run: Run, kind: str, record_id: int, changes: dict) -> dict:
    if kind in MONEY:
        return await stage(run, {"op": "update", "kind": kind, "record_id": record_id, "changes": changes})
    return await records.update(run.ctx, kind, record_id, changes)


async def _delete_record(run: Run, kind: str, record_id: int) -> dict:
    request = await records.request_delete(run.ctx, kind, record_id)
    run.reply.confirmations.append(Confirmation(**request))
    return {"holat": "hali o'chirilmadi, foydalanuvchidan tasdiq so'raladi",
            "description": request["description"]}


TOOLS: tuple[Tool, ...] = (
    Tool(
        "create_project",
        "Yangi buyurtma yaratadi: kerak bo'lsa mijozni ham. Avans aytilgan bo'lsa, advance ga yoz: u tasdiq "
        "kartasiga tushadi, loyihaning o'zi esa darhol saqlanadi. "
        "client_name bo'yicha mavjud mijoz topilsa, o'sha ishlatiladi. O'xshash ism topilsa xato va "
        "nomzodlar qaytadi: foydalanuvchidan so'ra, keyin client_id yoki new_client=true bilan qayta chaqir. "
        "client_name va client_id dan faqat bittasini ber. conflicts: shu kundagi boshqa s'yomkalar.",
        obj(
            ("type",),
            type=enum("Loyiha turi", fields.PROJECT_TYPES),
            client_name=s("Mijoz ismi, qo'shimchalarsiz: \"Aziz akaning\" emas, \"Aziz aka\""),
            client_id=i("Mavjud mijoz ID'si"),
            client_phone=s("Mijoz telefoni"),
            new_client=b("Foydalanuvchi bu boshqa, yangi odam ekanini tasdiqlagan bo'lsa true"),
            title=s("Loyiha nomi. Berilmasa mijoz ismi va turidan tuziladi"),
            advance=i("Bugun olingan avans, so'm"),
            advance_method=enum("Avans usuli", fields.PAYMENT_METHODS),
            **PROJECT_FIELDS,
        ),
        _create_project,
        "loyiha",
    ),
    Tool(
        "find_projects",
        "Loyihalarni qidiradi. Loyiha ID'si kerak bo'lganda birinchi shu chaqiriladi. Har birida narx, "
        "to'langan (paid), qarz (debt), xarajat (spent), foyda (profit) va holat bor. "
        "Filtrlarsiz hammasini qaytaradi.",
        obj(
            query=s("Mijoz ismi, loyiha nomi, turi yoki joyidan so'zlar"),
            client_id=i("Faqat shu mijozniki"),
            status=enum("Holat bo'yicha", fields.PROJECT_STATUSES),
            type=enum("Tur bo'yicha", fields.PROJECT_TYPES),
            active_only=b("true: topshirilgan va bekor qilinganlarsiz"),
        ),
        call(projects.find_projects),
    ),
    Tool(
        "get_project",
        "Bitta loyiha to'liq: to'lovlar, harajatlar, fayllar, holatlar tarixi, qarz va sof foyda. "
        "profit: kelishilgan narx minus harajat. cash_profit: hozirgacha tushgan pul minus harajat.",
        obj(("project_id",), project_id=PROJECT_ID),
        call(projects.get_project),
    ),
    Tool(
        "update_project",
        "Loyiha ma'lumotlarini o'zgartiradi (sana, vaqt, joy, narx, deadline...). Faqat o'zgaradigan "
        "maydonlarni ber, null maydonni tozalaydi. Holat uchun set_project_status ishlatiladi.",
        obj(
            ("project_id",),
            project_id=PROJECT_ID,
            title=s("Loyiha nomi"),
            type=enum("Loyiha turi", fields.PROJECT_TYPES),
            client_id=i("Boshqa mijozga o'tkazish"),
            **{k: nullable(v) for k, v in PROJECT_FIELDS.items()},
        ),
        _update_project,
        "loyiha o'zgarishi",
    ),
    Tool(
        "set_project_status",
        "Loyiha holatini o'zgartiradi va tarixga yozadi: \"montajga tushdi\", \"topshirdim\", \"bekor bo'ldi\".",
        obj(
            ("project_id", "status"),
            project_id=PROJECT_ID,
            status=enum("Yangi holat", fields.PROJECT_STATUSES),
            changed_on=s(f"Qachon o'zgargani, {DATE}. Berilmasa bugun"),
        ),
        call(projects.set_project_status),
        "loyiha holati",
    ),
    Tool(
        "add_client",
        "Buyurtmasiz, faqat mijozni saqlaydi. Yangi buyurtma bo'lsa create_project ning o'zi yetarli. "
        "created=false: bunday mijoz oldindan bor edi.",
        obj(
            ("name",),
            name=s("Ismi"),
            phone=s("Telefoni"),
            notes=s("Izoh"),
            force_new=b("O'xshash ism bor, lekin foydalanuvchi bu yangi odam deb tasdiqlagan bo'lsa true"),
        ),
        call(clients.add_client),
        "mijoz",
    ),
    Tool(
        "find_clients",
        "Mijozlarni ism yoki telefon bo'yicha qidiradi. So'rovsiz hammasini qaytaradi.",
        obj(query=s("Ism yoki telefon raqami qismi")),
        call(clients.find_clients),
    ),
    Tool(
        "get_client_history",
        "Mijozning butun tarixi: barcha loyihalari, jami to'lagani (total_paid) va qarzi (total_debt).",
        obj(("client_id",), client_id=i("Mijoz ID'si (find_clients dan)")),
        call(clients.get_client_history),
    ),
    Tool(
        "get_schedule",
        "Davrdagi s'yomkalar: vaqt, joy, mijoz va telefoni. \"Ertaga nima bor?\" kabi savolda list_tasks ni ham chaqir.",
        obj(("start", "end"), start=s(f"Birinchi kun, {DATE}"), end=s(f"Oxirgi kun, {DATE}")),
        call(projects.get_schedule),
    ),
    Tool(
        "get_deadlines",
        "Topshirish muddati yaqin yoki o'tib ketgan loyihalar. days_left manfiy bo'lsa, muddat o'tgan.",
        obj(within_days=i("Necha kun oldinga qarash, default 3")),
        call(projects.get_deadlines),
    ),
    Tool(
        "get_recent_records",
        "Oxirgi qo'shilgan yozuvlar, eng yangisi birinchi. \"Oxirgisi\", \"hozirgi yozganim\" deyilganda ishlatiladi.",
        obj(limit=i("Nechta, default 5"), kind=enum("Faqat shu tur", tuple(fields.KINDS))),
        call(records.get_recent),
    ),
    Tool(
        "update_record",
        "Saqlangan yozuvdagi xatoni tuzatadi (to'lov va harajatda o'zgarish tasdiq kartasiga tushadi). "
        "Loyiha va texnikaning o'z tool'lari bor. changes ichida faqat "
        f"o'zgaradigan maydonlar, null maydonni tozalaydi. Maydonlar: {_EDITABLE_HELP}. "
        "Qiymatlar formati qo'shish tool'laridagidek.",
        obj(
            ("kind", "record_id", "changes"),
            kind=enum("Yozuv turi", EDITABLE),
            record_id=i("Yozuv ID'si"),
            changes={"type": "object", "description": "Masalan {\"amount\": 54000}"},
        ),
        _update_record,
        "tuzatish",
    ),
    Tool(
        "delete_record",
        "Yozuvni o'chirishni so'raydi. Yozuv darhol o'chmaydi: tizim foydalanuvchiga nima o'chishini "
        "ko'rsatib, tasdiq oladi.",
        obj(
            ("kind", "record_id"),
            kind=enum("Yozuv turi", tuple(fields.KINDS)),
            record_id=i("Yozuv ID'si"),
        ),
        _delete_record,
    ),
    Tool(
        "update_settings",
        "Foydalanuvchi sozlamalari: ismi, vaqt zonasi, ertalabki brif, eslatma qo'ng'iroqlari, javob tili, bo'limlarni yoqish yoki o'chirish.",
        obj(
            name=s("Foydalanuvchini qanday chaqirish"),
            tz=s("IANA zona, masalan Asia/Tashkent"),
            brief_time=s("Ertalabki brif vaqti, HH:MM"),
            brief_enabled=b("Brif yuborilsinmi"),
            calls_enabled=b("Eslatma va vazifalar uchun Telegram qo'ng'irog'i. Yoqilgach, /qongiroq buyrug'ini bosib ulashni ayt"),
            language=enum(
                "Javob tili: " + ", ".join(f"{k} = {v}" for k, v in features.LANGUAGES.items()),
                tuple(features.LANGUAGES),
            ),
            modules=obj(**{key: b(title) for key, (title, _) in features.MODULES.items()})
            | {"description": "Faqat o'zgaradigan bo'limlar: true yoqadi, false o'chiradi (yozuvlar o'chmaydi)"},
        ),
        call(users.update_settings),
        "sozlama",
    ),
)

MODULE = Module("", TOOLS)
