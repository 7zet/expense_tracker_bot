"""Vazifalar va eslatmalar. Modul o'chirilsa ham, oldin qo'yilgan eslatmalar o'z vaqtida keladi."""

from agent.types import Tool
from modules.base import DATE, Module, b, call, i, obj, s
from services import planner

TOOLS: tuple[Tool, ...] = (
    Tool(
        "add_task",
        "To-do ro'yxatiga vazifa qo'shadi. Aniq soatda eslatish so'ralsa, set_reminder ishlatiladi.",
        obj(
            ("title",),
            title=s("Vazifa"),
            due_date=s(f"Muddati, {DATE}"),
            due_time=s("Muddat soati HH:MM, faqat aytilgan bo'lsa. Shu vaqtda xabar boradi"),
            project_id=i("Bog'liq loyiha ID'si"),
        ),
        call(planner.add_task),
        "vazifa",
    ),
    Tool(
        "complete_task",
        "Vazifani bajarildi deb belgilaydi.",
        obj(
            ("task_id",),
            task_id=i("Vazifa ID'si (list_tasks dan)"),
            done=b("false: belgini qaytarib olish"),
        ),
        call(planner.complete_task),
        "vazifa holati",
    ),
    Tool(
        "list_tasks",
        "Vazifalar, muddati yaqini birinchi.",
        obj(
            include_done=b("Bajarilganlari ham"),
            due_until=s(f"Muddati shu sanagacha, o'tib ketganlari ham kiradi, {DATE}"),
        ),
        call(planner.list_tasks),
    ),
    Tool(
        "set_reminder",
        "Aniq vaqtda xabar yuboradigan eslatma. Kun aytilib soat aytilmasa, soatini so'ra.",
        obj(
            ("text", "remind_at"),
            text=s("Nimani eslatish"),
            remind_at=s("Foydalanuvchi vaqti bilan 'YYYY-MM-DD HH:MM'"),
        ),
        call(planner.set_reminder),
        "eslatma",
    ),
    Tool("list_reminders", "Hali yuborilmagan eslatmalar.", obj(), call(planner.list_reminders)),
    Tool(
        "cancel_reminder",
        "Hali yuborilmagan eslatmani bekor qiladi.",
        obj(("reminder_id",), reminder_id=i("Eslatma ID'si (list_reminders dan)")),
        call(planner.cancel_reminder),
        "eslatma bekor qilindi",
    ),
)

MODULE = Module("tasks", TOOLS, commands=("qongiroq",), jobs=("tasks_due", "overdue"))
