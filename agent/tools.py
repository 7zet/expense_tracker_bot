"""Tool'lar: model uchun tavsif va sxema, ichida esa services/ funksiyalari.

Fayl yaratadigan tool'lar natijani run.reply.attachments ga qo'shadi."""

from typing import Any

from agent.types import Attachment, Confirmation, Run, Tool
from reports.build import excel_file, report_chart
from services import assets, clients, fields, finance, planner, projects, records, users

# --- sxema yordamchilari ---


def _s(description: str, **extra: Any) -> dict:
    return {"type": "string", "description": description, **extra}


def _i(description: str) -> dict:
    return {"type": "integer", "description": description}


def _b(description: str) -> dict:
    return {"type": "boolean", "description": description}


def _enum(description: str, options: tuple[str, ...]) -> dict:
    return _s(description, enum=list(options))


def _obj(required: tuple[str, ...] = (), **properties: dict) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }


def _nullable(schema: dict) -> dict:
    """Tahrirlashda null maydonni tozalaydi."""
    result = {**schema, "type": [schema["type"], "null"]}
    if "enum" in schema:
        result["enum"] = [*schema["enum"], None]
    return result


DATE = "YYYY-MM-DD"
PROJECT_ID = _i("Loyiha ID'si (find_projects dan)")
PROJECT_FIELDS = {
    "shoot_date": _s(f"S'yomka sanasi, {DATE}"),
    "shoot_time": _s("S'yomka vaqti, HH:MM"),
    "location": _s("S'yomka joyi"),
    "price": _i("Kelishilgan to'liq narx, so'm"),
    "deadline": _s(f"Topshirish muddati, {DATE}"),
    "notes": _s("Izoh"),
}
EQUIPMENT_FIELDS = {
    "serial": _s("Seriya raqami"),
    "price": _i("Sotib olingan narxi, so'm"),
    "holder": _s("Kimda yoki kimdan olingan"),
    "return_date": _s(f"Ijara qaytariladigan sana, {DATE}"),
    "notes": _s("Izoh"),
}
EDITABLE = tuple(k for k in fields.KINDS if k not in ("project", "equipment"))
_EDITABLE_HELP = "; ".join(f"{k}: {', '.join(fields.KINDS[k].fields)}" for k in EDITABLE)


# --- natijasi oddiy bo'lmagan tool'lar ---


async def _update_project(run: Run, project_id: int, **changes: Any) -> dict:
    return await projects.update_project(run.ctx, project_id, changes)


async def _update_equipment(run: Run, equipment_id: int, **changes: Any) -> dict:
    return await records.update(run.ctx, "equipment", equipment_id, changes)


async def _update_record(run: Run, kind: str, record_id: int, changes: dict) -> dict:
    return await records.update(run.ctx, kind, record_id, changes)


async def _delete_record(run: Run, kind: str, record_id: int) -> dict:
    request = await records.request_delete(run.ctx, kind, record_id)
    run.reply.confirmations.append(Confirmation(**request))
    return {"holat": "hali o'chirilmadi, foydalanuvchidan tasdiq so'raladi",
            "description": request["description"]}


async def _draft_debt_message(run: Run, project_id: int) -> dict:
    text = await finance.draft_debt_message(run.ctx, project_id)
    run.reply.forwards.append(text)
    return {"holat": "matn foydalanuvchiga alohida xabar bo'lib yuboriladi", "text": text}


async def _get_template(run: Run, name: str, project_id: int | None = None) -> dict:
    result = await planner.get_template(run.ctx, name, project_id=project_id)
    run.reply.forwards.append(result["text"])
    return {"holat": "matn foydalanuvchiga alohida xabar bo'lib yuboriladi", **result}


async def _make_report_chart(run: Run, start: str, end: str) -> dict:
    image = await report_chart(run.ctx, start, end)
    if image is None:
        return {"holat": "bu davrda kirim ham, chiqim ham yo'q, grafik yaratilmadi"}
    run.reply.attachments.append(Attachment(f"hisobot_{start}_{end}.png", image))
    return {"holat": "grafik foydalanuvchiga rasm bo'lib yuboriladi"}


async def _export_excel(run: Run) -> dict:
    name = f"videograf_{run.ctx.today.isoformat()}.xlsx"
    run.reply.attachments.append(Attachment(name, await excel_file(run.ctx)))
    return {"holat": "Excel fayl foydalanuvchiga yuboriladi", "fayl": name}


def _call(function: Any) -> Any:
    """Servis funksiyasini tool'ga o'raydi: birinchi argument doim serverdagi ctx."""

    async def handler(run: Run, **kwargs: Any) -> Any:
        return await function(run.ctx, **kwargs)

    return handler


TOOLS: tuple[Tool, ...] = (
    # --- mijoz va loyiha ---
    Tool(
        "create_project",
        "Yangi buyurtma yaratadi: kerak bo'lsa mijozni ham, avans aytilgan bo'lsa birinchi to'lovni ham. "
        "client_name bo'yicha mavjud mijoz topilsa, o'sha ishlatiladi. O'xshash ism topilsa xato va "
        "nomzodlar qaytadi: foydalanuvchidan so'ra, keyin client_id yoki new_client=true bilan qayta chaqir. "
        "client_name va client_id dan faqat bittasini ber. conflicts: shu kundagi boshqa s'yomkalar.",
        _obj(
            ("type",),
            type=_enum("Loyiha turi", fields.PROJECT_TYPES),
            client_name=_s("Mijoz ismi, qo'shimchalarsiz: \"Aziz akaning\" emas, \"Aziz aka\""),
            client_id=_i("Mavjud mijoz ID'si"),
            client_phone=_s("Mijoz telefoni"),
            new_client=_b("Foydalanuvchi bu boshqa, yangi odam ekanini tasdiqlagan bo'lsa true"),
            title=_s("Loyiha nomi. Berilmasa mijoz ismi va turidan tuziladi"),
            advance=_i("Bugun olingan avans, so'm"),
            advance_method=_enum("Avans usuli", fields.PAYMENT_METHODS),
            **PROJECT_FIELDS,
        ),
        _call(projects.create_project),
        "loyiha",
    ),
    Tool(
        "find_projects",
        "Loyihalarni qidiradi. Loyiha ID'si kerak bo'lganda birinchi shu chaqiriladi. Har birida narx, "
        "to'langan (paid), qarz (debt), xarajat (spent), foyda (profit) va holat bor. "
        "Filtrlarsiz hammasini qaytaradi.",
        _obj(
            query=_s("Mijoz ismi, loyiha nomi, turi yoki joyidan so'zlar"),
            client_id=_i("Faqat shu mijozniki"),
            status=_enum("Holat bo'yicha", fields.PROJECT_STATUSES),
            type=_enum("Tur bo'yicha", fields.PROJECT_TYPES),
            active_only=_b("true: topshirilgan va bekor qilinganlarsiz"),
        ),
        _call(projects.find_projects),
    ),
    Tool(
        "get_project",
        "Bitta loyiha to'liq: to'lovlar, harajatlar, fayllar, holatlar tarixi, qarz va sof foyda. "
        "profit: kelishilgan narx minus harajat. cash_profit: hozirgacha tushgan pul minus harajat.",
        _obj(("project_id",), project_id=PROJECT_ID),
        _call(projects.get_project),
    ),
    Tool(
        "update_project",
        "Loyiha ma'lumotlarini o'zgartiradi (sana, vaqt, joy, narx, deadline...). Faqat o'zgaradigan "
        "maydonlarni ber, null maydonni tozalaydi. Holat uchun set_project_status ishlatiladi.",
        _obj(
            ("project_id",),
            project_id=PROJECT_ID,
            title=_s("Loyiha nomi"),
            type=_enum("Loyiha turi", fields.PROJECT_TYPES),
            client_id=_i("Boshqa mijozga o'tkazish"),
            **{k: _nullable(v) for k, v in PROJECT_FIELDS.items()},
        ),
        _update_project,
        "loyiha o'zgarishi",
    ),
    Tool(
        "set_project_status",
        "Loyiha holatini o'zgartiradi va tarixga yozadi: \"montajga tushdi\", \"topshirdim\", \"bekor bo'ldi\".",
        _obj(
            ("project_id", "status"),
            project_id=PROJECT_ID,
            status=_enum("Yangi holat", fields.PROJECT_STATUSES),
            changed_on=_s(f"Qachon o'zgargani, {DATE}. Berilmasa bugun"),
        ),
        _call(projects.set_project_status),
        "loyiha holati",
    ),
    Tool(
        "add_client",
        "Buyurtmasiz, faqat mijozni saqlaydi. Yangi buyurtma bo'lsa create_project ning o'zi yetarli. "
        "created=false: bunday mijoz oldindan bor edi.",
        _obj(
            ("name",),
            name=_s("Ismi"),
            phone=_s("Telefoni"),
            notes=_s("Izoh"),
            force_new=_b("O'xshash ism bor, lekin foydalanuvchi bu yangi odam deb tasdiqlagan bo'lsa true"),
        ),
        _call(clients.add_client),
        "mijoz",
    ),
    Tool(
        "find_clients",
        "Mijozlarni ism yoki telefon bo'yicha qidiradi. So'rovsiz hammasini qaytaradi.",
        _obj(query=_s("Ism yoki telefon raqami qismi")),
        _call(clients.find_clients),
    ),
    Tool(
        "get_client_history",
        "Mijozning butun tarixi: barcha loyihalari, jami to'lagani (total_paid) va qarzi (total_debt).",
        _obj(("client_id",), client_id=_i("Mijoz ID'si (find_clients dan)")),
        _call(clients.get_client_history),
    ),
    # --- pul ---
    Tool(
        "add_payment",
        "Mijozdan kelgan pulni loyihaga yozadi (avans yoki qolgan qismi). Natijada yangi qarz qaytadi.",
        _obj(
            ("project_id", "amount"),
            project_id=PROJECT_ID,
            amount=_i("Summa, so'm"),
            paid_on=_s(f"To'langan sana, {DATE}. Berilmasa bugun"),
            method=_enum("To'lov usuli", fields.PAYMENT_METHODS),
            notes=_s("Izoh"),
        ),
        _call(finance.add_payment),
        "to'lov",
    ),
    Tool(
        "add_expense",
        "Bitta harajatni yozadi. Xabarda bir nechta harajat bo'lsa, har biri uchun alohida chaqir.",
        _obj(
            ("amount", "category"),
            amount=_i("Summa, so'm"),
            category=_enum(
                "Toifa. transport: taksi, benzin; texnika: karta, kabel, ta'mir; ijara: studiya yoki texnika "
                "ijarasi; aloqa: internet, telefon; obuna/dastur: Adobe va h.k.",
                fields.EXPENSE_CATEGORIES,
            ),
            description=_s("Nimaga, qisqa: \"taksi\""),
            spent_on=_s(f"Sana, {DATE}. Berilmasa bugun"),
            project_id=_i("Harajat aniq loyiha uchun qilingan bo'lsa, o'sha loyiha ID'si"),
        ),
        _call(finance.add_expense),
        "harajat",
    ),
    Tool(
        "get_debts",
        "Barcha qarzdorlar, eng kattasi birinchi: summa, jami, topshirilganiga necha kun bo'lgani.",
        _obj(),
        _call(finance.get_debts),
    ),
    Tool(
        "draft_debt_message",
        "Qarzdor mijozga yuborish uchun xushmuomala xabar tayyorlaydi. Matn foydalanuvchiga alohida xabar "
        "bo'lib boradi, shuning uchun javobingda uni takrorlama.",
        _obj(("project_id",), project_id=PROJECT_ID),
        _draft_debt_message,
    ),
    Tool(
        "get_summary",
        "Istalgan davr hisoboti: kirim (tushgan pul), chiqim, sof foyda, toifalar bo'yicha harajat, loyiha "
        "turlari bo'yicha kirim va foyda, eng ko'p to'lagan mijozlar. Ikki davrni solishtirish uchun ikki marta chaqir.",
        _obj(("start", "end"), start=_s(f"Birinchi kun, {DATE}"), end=_s(f"Oxirgi kun (shu kun ham kiradi), {DATE}")),
        _call(finance.get_summary),
    ),
    Tool(
        "make_report_chart",
        "Davr uchun grafik (rasm): kirim va chiqim kunlar yoki uzun davrda oylar bo'yicha, harajat toifalari. "
        "Foydalanuvchi grafik yoki rasm so'rasa chaqir. Raqamlarni aytish uchun get_summary ham kerak.",
        _obj(("start", "end"), start=_s(f"Birinchi kun, {DATE}"), end=_s(f"Oxirgi kun, {DATE}")),
        _make_report_chart,
    ),
    Tool(
        "export_excel",
        "Barcha ma'lumotlarni (loyihalar, to'lovlar, harajatlar, qarzlar, texnika, fayllar) Excel fayl qilib yuboradi.",
        _obj(),
        _export_excel,
    ),
    # --- kalendar ---
    Tool(
        "get_schedule",
        "Davrdagi s'yomkalar: vaqt, joy, mijoz va telefoni. \"Ertaga nima bor?\" kabi savolda list_tasks ni ham chaqir.",
        _obj(("start", "end"), start=_s(f"Birinchi kun, {DATE}"), end=_s(f"Oxirgi kun, {DATE}")),
        _call(projects.get_schedule),
    ),
    Tool(
        "get_deadlines",
        "Topshirish muddati yaqin yoki o'tib ketgan loyihalar. days_left manfiy bo'lsa, muddat o'tgan.",
        _obj(within_days=_i("Necha kun oldinga qarash, default 3")),
        _call(projects.get_deadlines),
    ),
    Tool(
        "get_shoot_checklist",
        "S'yomka oldi ro'yxati: o'sha kungi s'yomkalar, qo'ldagi texnika va tayyorgarlik punktlari.",
        _obj(day=_s(f"S'yomka kuni, {DATE}. Berilmasa ertaga")),
        _call(assets.get_shoot_checklist),
    ),
    # --- texnika va fayllar ---
    Tool(
        "add_equipment",
        "Texnikani ro'yxatga qo'shadi. Bu harajat yozmaydi: foydalanuvchi hozir sotib olganini aytsa, "
        "add_expense ni ham chaqir.",
        _obj(
            ("name", "category"),
            name=_s("Nomi, masalan Sony A7 IV"),
            category=_enum("Toifasi", fields.EQUIPMENT_CATEGORIES),
            status=_enum("Holati, default mavjud", fields.EQUIPMENT_STATUSES),
            **EQUIPMENT_FIELDS,
        ),
        _call(assets.add_equipment),
        "texnika",
    ),
    Tool(
        "update_equipment",
        "Texnika ma'lumoti yoki holatini o'zgartiradi: ijaraga berildi, qaytdi, ta'mirda. Holat mavjud "
        "bo'lsa, holder va return_date o'zi tozalanadi. null maydonni tozalaydi.",
        _obj(
            ("equipment_id",),
            equipment_id=_i("Texnika ID'si (list_equipment dan)"),
            name=_s("Nomi"),
            category=_enum("Toifasi", fields.EQUIPMENT_CATEGORIES),
            status=_enum("Holati", fields.EQUIPMENT_STATUSES),
            **{k: _nullable(v) for k, v in EQUIPMENT_FIELDS.items()},
        ),
        _update_equipment,
        "texnika o'zgarishi",
    ),
    Tool(
        "list_equipment",
        "Texnika ro'yxati: kimda, qachon qaytadi. Filtrlarsiz hammasini qaytaradi.",
        _obj(
            query=_s("Nomi, seriyasi yoki kimdaligidan so'z"),
            status=_enum("Holat bo'yicha", fields.EQUIPMENT_STATUSES),
            category=_enum("Toifa bo'yicha", fields.EQUIPMENT_CATEGORIES),
        ),
        _call(assets.list_equipment),
    ),
    Tool(
        "add_file_record",
        "Loyiha fayllari qaysi diskda turganini yozadi.",
        _obj(
            ("project_id", "disk"),
            project_id=PROJECT_ID,
            disk=_s("Disk nomi, masalan Samsung T7 #2"),
            path=_s("Papka yo'li"),
            size_gb={"type": "number", "description": "Hajmi, GB"},
            has_backup=_b("Zaxira nusxasi bormi. Aytilmasa false"),
            delete_after=_s(f"Shu sanadan keyin o'chirsa bo'ladi, {DATE}"),
        ),
        _call(assets.add_file_record),
        "fayl yozuvi",
    ),
    Tool(
        "find_files",
        "Loyiha fayllari qaysi diskda ekanini topadi yoki diskda nimalar borligini ko'rsatadi.",
        _obj(query=_s("Mijoz, loyiha, disk yoki papka nomidan so'zlar"), project_id=PROJECT_ID),
        _call(assets.find_files),
    ),
    # --- shablon, vazifa, eslatma ---
    Tool(
        "save_template",
        "Matn shablonini saqlaydi; shu nomli shablon bo'lsa, matnini almashtiradi. Matnda {mijoz}, {sana}, "
        "{summa}, {qarz} o'zgaruvchilari bo'lishi mumkin. Foydalanuvchi matnini o'zgartirmay saqla.",
        _obj(("name", "body"), name=_s("Nomi, masalan narxlar"), body=_s("To'liq matn")),
        _call(planner.save_template),
        "shablon",
    ),
    Tool(
        "get_template",
        "Shablonni foydalanuvchiga alohida xabar qilib yuboradi (\"narxlarimni yubor\"), javobingda takrorlama. "
        "project_id berilsa, o'zgaruvchilar to'ldiriladi. missing: to'ldirilmay qolganlari, ularni ayt.",
        _obj(("name",), name=_s("Shablon nomi"), project_id=_i("O'zgaruvchilar olinadigan loyiha")),
        _get_template,
    ),
    Tool("list_templates", "Barcha shablonlar, matni bilan.", _obj(), _call(planner.list_templates)),
    Tool(
        "add_task",
        "To-do ro'yxatiga vazifa qo'shadi. Aniq soatda eslatish so'ralsa, set_reminder ishlatiladi.",
        _obj(
            ("title",),
            title=_s("Vazifa"),
            due_date=_s(f"Muddati, {DATE}"),
            project_id=_i("Bog'liq loyiha ID'si"),
        ),
        _call(planner.add_task),
        "vazifa",
    ),
    Tool(
        "complete_task",
        "Vazifani bajarildi deb belgilaydi.",
        _obj(
            ("task_id",),
            task_id=_i("Vazifa ID'si (list_tasks dan)"),
            done=_b("false: belgini qaytarib olish"),
        ),
        _call(planner.complete_task),
        "vazifa holati",
    ),
    Tool(
        "list_tasks",
        "Vazifalar, muddati yaqini birinchi.",
        _obj(
            include_done=_b("Bajarilganlari ham"),
            due_until=_s(f"Muddati shu sanagacha, o'tib ketganlari ham kiradi, {DATE}"),
        ),
        _call(planner.list_tasks),
    ),
    Tool(
        "set_reminder",
        "Aniq vaqtda xabar yuboradigan eslatma. Kun aytilib soat aytilmasa, soatini so'ra.",
        _obj(
            ("text", "remind_at"),
            text=_s("Nimani eslatish"),
            remind_at=_s("Foydalanuvchi vaqti bilan 'YYYY-MM-DD HH:MM'"),
        ),
        _call(planner.set_reminder),
        "eslatma",
    ),
    Tool("list_reminders", "Hali yuborilmagan eslatmalar.", _obj(), _call(planner.list_reminders)),
    Tool(
        "cancel_reminder",
        "Hali yuborilmagan eslatmani bekor qiladi.",
        _obj(("reminder_id",), reminder_id=_i("Eslatma ID'si (list_reminders dan)")),
        _call(planner.cancel_reminder),
        "eslatma bekor qilindi",
    ),
    # --- tuzatish va sozlama ---
    Tool(
        "get_recent_records",
        "Oxirgi qo'shilgan yozuvlar, eng yangisi birinchi. \"Oxirgisi\", \"hozirgi yozganim\" deyilganda ishlatiladi.",
        _obj(limit=_i("Nechta, default 5"), kind=_enum("Faqat shu tur", tuple(fields.KINDS))),
        _call(records.get_recent),
    ),
    Tool(
        "update_record",
        "Mavjud yozuvdagi xatoni tuzatadi. Loyiha va texnikaning o'z tool'lari bor. changes ichida faqat "
        f"o'zgaradigan maydonlar, null maydonni tozalaydi. Maydonlar: {_EDITABLE_HELP}. "
        "Qiymatlar formati qo'shish tool'laridagidek.",
        _obj(
            ("kind", "record_id", "changes"),
            kind=_enum("Yozuv turi", EDITABLE),
            record_id=_i("Yozuv ID'si"),
            changes={"type": "object", "description": "Masalan {\"amount\": 54000}"},
        ),
        _update_record,
        "tuzatish",
    ),
    Tool(
        "delete_record",
        "Yozuvni o'chirishni so'raydi. Yozuv darhol o'chmaydi: tizim foydalanuvchiga nima o'chishini "
        "ko'rsatib, tasdiq oladi.",
        _obj(
            ("kind", "record_id"),
            kind=_enum("Yozuv turi", tuple(fields.KINDS)),
            record_id=_i("Yozuv ID'si"),
        ),
        _delete_record,
    ),
    Tool(
        "update_settings",
        "Foydalanuvchi sozlamalari: ismi, vaqt zonasi, ertalabki brif vaqti yoki uni o'chirish.",
        _obj(
            name=_s("Foydalanuvchini qanday chaqirish"),
            tz=_s("IANA zona, masalan Asia/Tashkent"),
            brief_time=_s("Ertalabki brif vaqti, HH:MM"),
            brief_enabled=_b("Brif yuborilsinmi"),
        ),
        _call(users.update_settings),
        "sozlama",
    ),
)
