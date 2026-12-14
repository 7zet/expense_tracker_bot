"""Bo'limlarni yoqish-o'chirish va javob tili."""

from agent.prompt import RULES, dynamic_context
from agent.tools import TOOLS
from modules import ALL, COMMANDS, JOBS
from scheduler.notifier import Notifier
from services import assets, features, finance, overview, planner, projects, users
from services.text import reading, to_latin
from services.users import open_context
from tests.conftest import NOW
from tests.test_agent import agent, say, use
from tests.test_bot import Stand


async def switched(ctx, **modules):
    await users.update_settings(ctx, modules=modules)
    return await open_context(ctx.db, ctx.user_id, NOW)


def names(request, deferred=None):
    return {t["name"] for t in request["tools"] if deferred is None or bool(t.get("defer_loading")) is deferred}


def test_every_module_is_described():
    assert {m.key for m in ALL} - {""} == set(features.MODULES)
    from bot.handlers import COMMANDS as BOT
    assert set(COMMANDS) <= set(BOT)
    assert all(hasattr(Notifier, f"_{kind}") for kind in JOBS)


async def test_agent_gets_only_enabled_tools(ctx):
    a, client = agent(say("1"), say("2"), use(("list_equipment", {})), say("3"))
    await a.handle(ctx, "x")
    everything = names(client.requests[0])
    assert {t.name for t in TOOLS} < everything
    # Kam ishlatiladigan bo'limlar kerak bo'lganda yuklanadi: doimiy ro'yxat 30 dan oshmaydi
    assert "list_equipment" in names(client.requests[0], deferred=True) and len(names(client.requests[0], deferred=False)) <= 31
    assert "list_equipment" in client.requests[0]["system"][0]["text"]  # aks holda model ularni qidirmaydi
    off = await switched(ctx, equipment=False, files=False, templates=False)
    await a.handle(off, "x")
    assert names(client.requests[1]) == everything - names(client.requests[0], deferred=True) - {"tool_search_tool_bm25"}
    assert "O'chirilgan bo'limlar: Texnika, Fayllar, Shablonlar" in client.requests[1]["system"][1]["text"]
    await a.handle(off, "texnikam?")
    assert client.results()[0]["is_error"]  # model eslab qolgan nom bilan ham chaqira olmaydi


async def test_switching_off_hides_but_keeps_records(ctx):
    await finance.add_expense(ctx, 1000, "ovqat")
    await projects.create_project(ctx, client_name="Aziz", type="to'y", price=500)
    await planner.add_task(ctx, "x", due_date=ctx.today)
    await assets.add_equipment(ctx, "Sony", "kamera", status="ijaraga olingan", return_date="2026-12-12")
    off = await switched(ctx, finance=False, tasks=False, equipment=False)
    day = await overview.get_day_overview(off)
    assert (day["debt_count"], day["tasks"], day["returns"]) == (0, [], [])
    assert (await overview.get_calendar(off, "2026-12-01", "2026-12-31"))["tasks"] == []
    on = await switched(off, finance=True, tasks=True)
    assert on.off == {"equipment"}
    day = await overview.get_day_overview(on)
    assert (day["debt_total"], len(day["tasks"])) == (500, 1)


async def test_command_of_disabled_module(db, ctx):
    await switched(ctx, equipment=False)
    stand = Stand(db)
    await stand.text("/texnika")
    assert "\"Texnika\" bo'limi o'chirilgan" in stand.telegram.texts[0]
    await stand.text("/sozlamalar")
    assert "O'chirilgan: Texnika" in stand.telegram.texts[1]


async def test_language_goes_to_model_without_breaking_cache(ctx):
    a, client = agent(say("1"), say("2"))
    await a.handle(ctx, "x")
    await users.update_settings(ctx, language="ru")
    await a.handle(ctx, "x")
    first, second = client.requests
    assert "lotin" in first["system"][1]["text"] and "Javob tili: ruscha" in second["system"][1]["text"]
    assert first["system"][0] == second["system"][0] and "O'zbek tilida" not in RULES
    assert "Javob tili: o'zbekcha, lotin" in dynamic_context(ctx, None)


def test_to_latin():
    for source, expected in (
        ("Тўй бўлди", "To'y bo'ldi"), ("Ғайрат қарз", "G'ayrat qarz"), ("Етти елка, поезд", "Yetti yelka, poyezd"),
        ("ЧИЛОНЗОР", "CHILONZOR"), ("Шаҳноза Юсупова", "Shahnoza Yusupova"), ("Aziz 45", "Aziz 45"),
    ):
        assert to_latin(source) == expected


def test_reading_hint():
    assert reading("Таксига 45 минг кетди") == "Taksiga 45 ming ketdi"
    assert reading("mn bgn zkz oldim") == "men bugun zakaz oldim"
    for plain in ("Bugun taksiga 45 ming", "Сколько мне должен Азиз?", "Покажи расходы за месяц", ""):
        assert reading(plain) is None


async def test_model_sees_original_and_reading(ctx):
    a, client = agent(say("ok"))
    await a.handle(ctx, "Таксига 45 минг")
    assert client.requests[0]["messages"][-1]["content"] == "Таксига 45 минг\n\n[o'qilishi: Taksiga 45 ming]"
    assert (await users.get_history(ctx))[0]["user"] == "Таксига 45 минг"
