"""Tez-tez yuboriladigan tayyor matnlar."""

from agent.types import Run, Tool
from modules.base import Module, call, i, obj, s
from services import planner


async def _get_template(run: Run, name: str, project_id: int | None = None) -> dict:
    result = await planner.get_template(run.ctx, name, project_id=project_id)
    run.reply.forwards.append(result["text"])
    return {"holat": "matn foydalanuvchiga alohida xabar bo'lib yuboriladi", **result}


TOOLS: tuple[Tool, ...] = (
    Tool(
        "save_template",
        "Matn shablonini saqlaydi; shu nomli shablon bo'lsa, matnini almashtiradi. Matnda {mijoz}, {sana}, "
        "{summa}, {qarz} o'zgaruvchilari bo'lishi mumkin. Foydalanuvchi matnini o'zgartirmay saqla.",
        obj(("name", "body"), name=s("Nomi, masalan narxlar"), body=s("To'liq matn")),
        call(planner.save_template),
        "shablon",
    ),
    Tool(
        "get_template",
        "Shablonni foydalanuvchiga alohida xabar qilib yuboradi (\"narxlarimni yubor\"), javobingda takrorlama. "
        "project_id berilsa, o'zgaruvchilar to'ldiriladi. missing: to'ldirilmay qolganlari, ularni ayt.",
        obj(("name",), name=s("Shablon nomi"), project_id=i("O'zgaruvchilar olinadigan loyiha")),
        _get_template,
    ),
    Tool("list_templates", "Barcha shablonlar, matni bilan.", obj(), call(planner.list_templates)),
)

MODULE = Module("templates", TOOLS, rare=True)
