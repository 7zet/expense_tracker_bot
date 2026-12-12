from bot import render
from bot.sending import LIMIT, _units, split
from services import assets, finance, overview, planner, projects
from tests.conftest import later


async def project(ctx, name="Aziz", **kw):
    return (await projects.create_project(ctx, client_name=name, **{"type": "to'y", **kw}))["project"]["id"]


async def test_today_empty_is_short(ctx):
    text = render.today(await overview.get_day_overview(ctx))
    assert text == "📅 12-dekabr, shanba\n\nBugun rejada hech narsa yo'q."


async def test_today_full(ctx):
    pid = await project(ctx, client_phone="901234567", shoot_date="2026-12-12", shoot_time="10:00",
                        location="Chilonzor", price=5_000_000, deadline="2026-12-11")
    await planner.add_task(ctx, "Sardorga yozish", due_date="2026-12-10")
    await planner.set_reminder(ctx, "Qo'ng'iroq", "2026-12-12 18:30")
    await planner.set_reminder(ctx, "Ertangi", "2026-12-13 18:30")
    await assets.add_equipment(ctx, "Dron", "dron", status="ijaraga olingan", holder="Olim", return_date="2026-12-13")
    await assets.add_file_record(ctx, pid, "T7", delete_after="2026-12-01")
    text = render.today(await overview.get_day_overview(ctx))
    for part in (
        "10:00 | Aziz (to'y) | Chilonzor | Aziz, 901234567", "1 kun o'tib ketdi",
        "Sardorga yozish (muddati 10-dekabr edi)", "18:30 Qo'ng'iroq", "Dron (ijaraga olingan, Olim): ertaga",
        "T7 dan o'chirsa bo'ladi", "zaxira nusxasi yo'q", "Qarzlar: 1 ta, 5 000 000 so'm",
    ):
        assert part in text
    assert "Ertangi" not in text


async def test_week_groups_days_and_stops_at_seven(ctx):
    for name, day in (("A", "2026-12-12"), ("B", "2026-12-18"), ("C", "2026-12-18"), ("D", "2026-12-19")):
        await project(ctx, name, shoot_date=day)
    text = render.week(await overview.get_week_overview(ctx))
    assert text.count("📅") == 2 and "C (to'y)" in text and "D (to'y)" not in text
    assert "s'yomka yo'q" in render.week({"shoots": [], "deadlines": []})


async def test_debts(ctx):
    assert "Hech kim" in render.debts(await finance.get_debts(ctx))
    pid = await project(ctx, price=3_000_000)
    await projects.set_project_status(ctx, pid, "topshirildi", changed_on="2026-12-02")
    text = render.debts(await finance.get_debts(ctx))
    assert "Aziz, Aziz (to'y): 3 000 000 so'm (topshirilganiga 10 kun)" in text


async def test_month_report_compares_same_days(ctx):
    pid = await project(ctx)
    await finance.add_payment(ctx, pid, 2_000_000, paid_on="2026-11-12")
    await finance.add_payment(ctx, pid, 9_000_000, paid_on="2026-11-13")  # solishtirishga kirmaydi
    await finance.add_payment(ctx, pid, 3_000_000)
    await finance.add_expense(ctx, 500_000, "texnika")
    data = await overview.get_month_report(ctx)
    text = render.summary(data["current"], data["previous"])
    for part in ("1-dekabr - 12-dekabr", "Kirim: 3 000 000 so'm (+50%)", "Chiqim: 500 000 so'm\n",
                 "Sof foyda: 2 500 000 so'm (+25%)", "texnika: 500 000 so'm", "1-noyabr - 12-noyabr davriga"):
        assert part in text


async def test_month_report_when_previous_month_is_shorter(ctx):
    data = await overview.get_month_report(later(ctx, days=108))  # 2027-03-30
    assert (data["previous"]["start"], data["previous"]["end"]) == ("2027-02-01", "2027-02-28")


async def test_equipment(ctx):
    assert "bo'sh" in render.equipment([])
    await assets.add_equipment(ctx, "Sony", "kamera")
    await assets.add_equipment(ctx, "Dron", "dron", status="ijaraga berilgan", holder="Olim", return_date="2026-12-20")
    text = render.equipment(await assets.list_equipment(ctx))
    assert "Mavjud\n• #1 Sony (kamera)" in text
    assert "#2 Dron (dron, Olim, qaytarish 20-dekabr)" in text


def test_split():
    assert split("salom") == ["salom"]
    assert split("a" * 6 + "\n" + "b" * 6, 10) == ["a" * 6, "b" * 6]
    for text in ("so'z " * 3000, "x" * 9000, "😀" * 5000, "qator\n" * 2000):
        parts = split(text)
        assert all(0 < _units(p) <= LIMIT for p in parts)
        assert "".join("".join(parts).split()) == "".join(text.split())
