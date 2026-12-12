import pytest

from services import assets, planner, projects, records, users
from services.errors import InvalidInput, NotFound
from tests.conftest import later


async def project(ctx, name="Aziz", **kw):
    r = await projects.create_project(ctx, client_name=name, type="to'y", **kw)
    return r["project"]["id"]


async def test_equipment_rent_and_return(ctx):
    cam = await assets.add_equipment(ctx, "Sony A7 IV", "kamera", price=25_000_000, serial="SN1")
    await records.update(ctx, "equipment", cam["id"], {
        "status": "ijaraga berilgan", "holder": "Sardor", "return_date": "2026-12-13"})
    assert [r["days_left"] for r in await assets.get_equipment_returns(ctx)] == [1]
    assert len(await assets.list_equipment(ctx, "sony", category="kamera")) == 1
    back = await records.update(ctx, "equipment", cam["id"], {"status": "mavjud"})
    assert back["holder"] is back["return_date"] is None
    assert await assets.get_equipment_returns(later(ctx, days=5)) == []


async def test_checklist_is_for_tomorrow_with_equipment_in_hand(ctx):
    await project(ctx, shoot_date="2026-12-13")
    await assets.add_equipment(ctx, "Sony", "kamera")
    await assets.add_equipment(ctx, "Dron", "dron", status="ijaraga olingan")
    await assets.add_equipment(ctx, "Linza", "linza", status="ta'mirda")
    c = await assets.get_shoot_checklist(ctx)
    assert c["date"] == "2026-12-13" and len(c["shoots"]) == 1 and len(c["steps"]) == 3
    assert [e["name"] for e in c["equipment"]] == ["Sony", "Dron"]


async def test_files(ctx):
    a, b = await project(ctx), await project(ctx, "Sardor")
    await assets.add_file_record(ctx, a, "Samsung T7 #2", path="/toylar/aziz", size_gb=512.5)
    await assets.add_file_record(ctx, b, "WD", has_backup=True, delete_after="2026-12-12")
    assert [f["disk"] for f in await assets.find_files(ctx, "Azizning to'yi")] == ["Samsung T7 #2"]
    assert len(await assets.find_files(ctx, "samsung")) == 1
    alerts = await assets.get_file_alerts(ctx)
    assert [f["project_id"] for f in alerts["no_backup"]] == [a]
    assert [f["project_id"] for f in alerts["to_delete"]] == [b]
    await projects.set_project_status(ctx, a, "topshirildi")
    assert (await assets.get_file_alerts(ctx))["no_backup"] == []


async def test_template_upsert_and_fill(ctx):
    pid = await project(ctx, price=5_000_000, advance=1_000_000)
    assert (await planner.save_template(ctx, "Narxlar", "eski"))["created"]
    body = "{mijoz}, {sana}: {summa}, qarz {qarz}. {boshqa}"
    assert not (await planner.save_template(ctx, "narxlar", body))["created"]
    assert len(await planner.list_templates(ctx)) == 1
    t = await planner.get_template(ctx, "narx", project_id=pid)
    assert t["text"] == "Aziz, {sana}: 5 000 000 so'm, qarz 4 000 000 so'm. {boshqa}"
    assert t["missing"] == ["sana"]
    with pytest.raises(NotFound):
        await planner.get_template(ctx, "shartnoma")


async def test_template_rename_clash(ctx):
    await planner.save_template(ctx, "A", "x")
    b = await planner.save_template(ctx, "B", "y")
    with pytest.raises(InvalidInput):
        await records.update(ctx, "template", b["id"], {"name": "a"})
    await records.update(ctx, "template", b["id"], {"name": "Shartnoma"})
    assert (await planner.get_template(ctx, "shartnoma"))["text"] == "y"


async def test_tasks(ctx):
    await planner.add_task(ctx, "muddatsiz")
    late = await planner.add_task(ctx, "kechikkan", due_date="2026-12-10")
    await planner.add_task(ctx, "ertaga", due_date="2026-12-13")
    assert [t["title"] for t in await planner.list_tasks(ctx)] == ["kechikkan", "ertaga", "muddatsiz"]
    assert [t["title"] for t in await planner.list_tasks(ctx, due_until=ctx.today)] == ["kechikkan"]
    assert (await planner.complete_task(ctx, late["id"]))["done_at"]
    assert len(await planner.list_tasks(ctx)) == 2
    assert len(await planner.list_tasks(ctx, include_done=True)) == 3
    assert (await planner.complete_task(ctx, late["id"], done=False))["done_at"] is None


async def test_reminder_uses_user_timezone(ctx):
    r = await planner.set_reminder(ctx, "Sardorga qo'ng'iroq", "2026-12-13 10:00")
    assert r["remind_at"] == "2026-12-13 10:00"
    before, after = later(ctx, hours=18, minutes=59), later(ctx, hours=19)
    assert await planner.get_user_due_reminders(before) == []
    assert [(d["id"], d["late"]) for d in await planner.get_user_due_reminders(after)] == [(r["id"], False)]
    assert (await planner.get_user_due_reminders(later(after, minutes=6)))[0]["late"]
    await planner.mark_reminder_sent(after, r["id"])
    assert await planner.get_user_due_reminders(after) == []
    assert await planner.list_reminders(ctx) == []
    with pytest.raises(NotFound):
        await planner.cancel_reminder(after, r["id"])


async def test_reminder_past_rejected_and_cancel(ctx):
    with pytest.raises(InvalidInput):
        await planner.set_reminder(ctx, "x", "2026-12-12 14:59")
    await users.update_settings(ctx, tz="Europe/London")
    r = await planner.set_reminder(ctx, "x", "2026-12-12 15:01")
    await planner.cancel_reminder(ctx, r["id"])
    assert await planner.list_reminders(ctx) == []
