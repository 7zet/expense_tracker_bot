"""Pul: harajat, to'lov, qarzlar, hisobot va Excel. Yozuvlar faqat tasdiqdan keyin saqlanadi."""

from typing import Any

from agent.types import Attachment, Run, Tool
from modules.base import DATE, PROJECT_ID, Module, b, call, enum, i, obj, s, stage
from reports.build import excel_file, report_chart
from services import fields, finance, pending


async def _add_payment(run: Run, paid_on: str | None = None, **values: Any) -> dict:
    values["paid_on"] = paid_on or run.ctx.today.isoformat()
    return await stage(run, {"op": "add", "kind": "payment", "values": values})


async def _add_expense(run: Run, spent_on: str | None = None, **values: Any) -> dict:
    values["spent_on"] = spent_on or run.ctx.today.isoformat()
    return await stage(run, {"op": "add", "kind": "expense", "values": values})


async def _edit_card(
    run: Run, card_id: int, item: int, changes: dict | None = None, remove: bool = False
) -> dict:
    row = await pending.revise_card(run.ctx, card_id, item, changes=changes, remove=remove)
    run.cards[card_id] = row
    if row is None:
        return {"holat": "karta bo'shab qoldi va olib tashlandi, hech narsa saqlanmadi"}
    return {"holat": "karta yangilandi, foydalanuvchiga qayta ko'rsatiladi", "karta": row["description"]}


async def _draft_debt_message(run: Run, project_id: int) -> dict:
    text = await finance.draft_debt_message(run.ctx, project_id)
    run.reply.forwards.append(text)
    return {"holat": "matn foydalanuvchiga alohida xabar bo'lib yuboriladi", "text": text}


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


TOOLS: tuple[Tool, ...] = (
    Tool(
        "edit_card",
        "Tasdiq kutayotgan pul kartasidagi yozuvni tuzatadi (changes) yoki olib tashlaydi (remove=true). "
        "Karta va yozuv raqami suhbat ma'lumotida turadi. Saqlangan yozuv uchun update_record ishlatiladi.",
        obj(
            ("card_id", "item"),
            card_id=i("Karta raqami"),
            item=i("Kartadagi yozuv raqami, 1 dan boshlab"),
            changes={"type": "object", "description": "Faqat o'zgaradigan maydonlar, masalan {\"amount\": 54000}. "
                     "Harajat: amount, category, description, spent_on, project_id. "
                     "To'lov: amount, project_id, paid_on, method, notes"},
            remove=b("true: yozuv kartadan olib tashlanadi"),
        ),
        _edit_card,
    ),
    Tool(
        "add_payment",
        "Mijozdan kelgan pulni (avans yoki qolgan qismi) tasdiq kartasiga qo'shadi. debt_after: saqlangandan keyingi qarz.",
        obj(
            ("project_id", "amount"),
            project_id=PROJECT_ID,
            amount=i("Summa, so'm"),
            paid_on=s(f"To'langan sana, {DATE}. Berilmasa bugun"),
            method=enum("To'lov usuli", fields.PAYMENT_METHODS),
            notes=s("Izoh"),
        ),
        _add_payment,
    ),
    Tool(
        "add_expense",
        "Bitta harajatni tasdiq kartasiga qo'shadi. Xabarda bir nechta harajat bo'lsa, har biri uchun alohida chaqir.",
        obj(
            ("amount", "category"),
            amount=i("Summa, so'm"),
            category=enum(
                "Toifa. transport: taksi, benzin; texnika: karta, kabel, ta'mir; ijara: studiya yoki texnika "
                "ijarasi; aloqa: internet, telefon; obuna/dastur: Adobe va h.k.",
                fields.EXPENSE_CATEGORIES,
            ),
            description=s("Nimaga, qisqa: \"taksi\""),
            spent_on=s(f"Sana, {DATE}. Berilmasa bugun"),
            project_id=i("Harajat aniq loyiha uchun qilingan bo'lsa, o'sha loyiha ID'si"),
        ),
        _add_expense,
    ),
    Tool(
        "get_debts",
        "Barcha qarzdorlar, eng kattasi birinchi: summa, jami, topshirilganiga necha kun bo'lgani.",
        obj(),
        call(finance.get_debts),
    ),
    Tool(
        "draft_debt_message",
        "Qarzdor mijozga yuborish uchun xushmuomala xabar tayyorlaydi. Matn foydalanuvchiga alohida xabar "
        "bo'lib boradi, shuning uchun javobingda uni takrorlama.",
        obj(("project_id",), project_id=PROJECT_ID),
        _draft_debt_message,
    ),
    Tool(
        "get_summary",
        "Istalgan davr hisoboti: kirim (tushgan pul), chiqim, sof foyda, toifalar bo'yicha harajat, loyiha "
        "turlari bo'yicha kirim va foyda, eng ko'p to'lagan mijozlar. Ikki davrni solishtirish uchun ikki marta chaqir.",
        obj(("start", "end"), start=s(f"Birinchi kun, {DATE}"), end=s(f"Oxirgi kun (shu kun ham kiradi), {DATE}")),
        call(finance.get_summary),
    ),
    Tool(
        "make_report_chart",
        "Davr uchun grafik (rasm): kirim va chiqim kunlar yoki uzun davrda oylar bo'yicha, harajat toifalari. "
        "Foydalanuvchi grafik yoki rasm so'rasa chaqir. Raqamlarni aytish uchun get_summary ham kerak.",
        obj(("start", "end"), start=s(f"Birinchi kun, {DATE}"), end=s(f"Oxirgi kun, {DATE}")),
        _make_report_chart,
    ),
    Tool(
        "export_excel",
        "Barcha ma'lumotlarni (loyihalar, to'lovlar, harajatlar, qarzlar, texnika, fayllar) Excel fayl qilib yuboradi.",
        obj(),
        _export_excel,
    ),
)

MODULE = Module(
    "finance", TOOLS, commands=("qarzlar", "hisobot", "excel"), jobs=("weekly", "monthly", "monthly_chart"),
)
