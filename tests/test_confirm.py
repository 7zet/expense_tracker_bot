"""Pul yozuvlari tasdiqdan keyin saqlanadi, qolganlari darhol saqlanib, bitta tugma bilan qaytadi."""

import asyncio
import json
from dataclasses import replace

import psycopg
import pytest

from db.migrate import migrate
from services import assets, audit, clients, finance, pending, planner, projects, records, users
from services.errors import Conflict, InvalidInput, NotFound
from tests.conftest import NOW, later
from tests.test_agent import agent, say, use
from tests.test_bot import Stand

TAXI = ("add_expense", {"amount": 45_000, "category": "transport", "description": "taksi"})
CARD = ("add_expense", {"amount": 180_000, "category": "texnika", "description": "xotira karta"})


async def spent(ctx):
    return (await finance.get_summary(ctx, "2026-01-01", ctx.today))["expense"]


def buttons(call):
    rows = call.reply_markup.inline_keyboard if call.reply_markup else []
    return {b.text: b.callback_data for row in rows for b in row}


async def ask(db, *script, text="taksiga 45 ming, kartaga 180 ming"):
    stand = Stand(db, *script)
    await stand.text(text)
    return stand, buttons(stand.telegram.named("SendMessage")[-1])


# --- karta ---


async def test_several_records_share_one_card(db, ctx):
    stand, keys = await ask(db, use(TAXI, CARD), say(""))
    assert list(keys) == ["✅ Saqlash", "✏️ Tahrirlash", "❌ Bekor"]
    assert stand.telegram.texts[0] == (
        "💰 Saqlaymizmi?\n1. Harajat: 45 000 so'm, taksi (transport), 12-dekabr\n"
        "2. Harajat: 180 000 so'm, xotira karta (texnika), 12-dekabr")
    assert await spent(ctx) == 0
    await stand.press(keys["✅ Saqlash"], user=2)  # boshqa odam tasdiqlay olmaydi
    assert await spent(ctx) == 0
    await stand.press(keys["✅ Saqlash"])
    assert await spent(ctx) == 225_000
    assert stand.telegram.texts[-1].count("✅ Harajat #") == 2


async def test_card_survives_restart_and_other_messages(db, ctx):
    _, keys = await ask(db, use(TAXI), say(""))
    restarted = Stand(db, say("Salom"))
    await restarted.text("salom")
    assert "Harajat: 45 000 so'm" in restarted.claude.requests[0]["system"][1]["text"]
    await restarted.press(keys["✅ Saqlash"])
    assert await spent(ctx) == 45_000


async def test_double_press_saves_once(db, ctx):
    stand, keys = await ask(db, use(TAXI), say(""))
    await asyncio.gather(*(stand.press(keys["✅ Saqlash"]) for _ in range(3)))
    assert await spent(ctx) == 45_000
    card = await pending.save_card(ctx, [(await pending.draft(ctx, {
        "op": "add", "kind": "expense", "values": {"amount": 5, "category": "ovqat", "spent_on": "2026-12-12"}}))["operation"]])
    done = await asyncio.gather(*(pending.confirm_card(ctx, card["token"]) for _ in range(5)), return_exceptions=True)
    assert sum(isinstance(r, NotFound) for r in done) == 4 and await spent(ctx) == 45_005


async def test_reject(db, ctx):
    stand, keys = await ask(db, use(TAXI), say(""))
    await stand.press(keys["❌ Bekor"])
    assert stand.telegram.texts[-1] == "Xo'p, saqlamadim."
    await stand.press(keys["✅ Saqlash"])
    assert "Saqlanmadi" in stand.telegram.texts[-1] and await spent(ctx) == 0


async def test_edit_makes_old_button_useless(db, ctx):
    stand, keys = await ask(db, use(TAXI, CARD), say(""))
    await stand.press(keys["✏️ Tahrirlash"])
    assert "Nimani o'zgartiramiz" in stand.telegram.texts[-1]
    assert stand.telegram.named("EditMessageReplyMarkup") == []  # tugmalar qoladi
    card_id = (await pending.list_cards(ctx))[0]["id"]
    stand.claude.script += [use(("edit_card", {"card_id": card_id, "item": 1, "changes": {"amount": 54_000}}),
                                ("edit_card", {"card_id": card_id, "item": 2, "remove": True})), say("Tuzatdim")]
    await stand.text("taksi 54 ming edi, kartani olib tashla")
    last = stand.telegram.named("SendMessage")[-1]
    assert "54 000 so'm" in last.text and "xotira" not in last.text
    await stand.press(keys["✅ Saqlash"])  # eski xabarda hali 45 ming yozilgan
    assert await spent(ctx) == 0
    await stand.press(buttons(last)["✅ Saqlash"])
    assert await spent(ctx) == 54_000


async def test_typed_yes_belongs_only_to_the_last_shown_card(ctx):
    a, client = agent(use(TAXI), say(""), say("Aziz bilanmi?"), say("Tushundim"))
    await a.handle(ctx, "taksi 45 ming")
    await a.handle(later(ctx, minutes=1), "Sardor bilan gaplashdim")
    await a.handle(later(ctx, minutes=2), "ha")  # bu "Aziz bilanmi?" ga javob
    assert await spent(ctx) == 0 and len(client.requests) == 4
    assert len(await pending.list_cards(ctx)) == 1


@pytest.mark.parametrize("answer,total", [
    ("ha", 45_000), ("Ҳа", 45_000), ("saqla", 45_000), ("yo'q", 0), ("o'chir", 0), ("bekor qil", 0)])
async def test_typed_answers(ctx, answer, total):
    a, _ = agent(use(TAXI), say(""), say("?"))
    await a.handle(ctx, "taksi 45 ming")
    await a.handle(ctx, answer)
    assert await spent(ctx) == total


async def test_fixing_saved_money_also_needs_a_card(ctx):
    e = await finance.add_expense(ctx, 45_000, "transport", description="taksi")
    fix = ("update_record", {"kind": "expense", "record_id": e["id"], "changes": {"amount": 54_000}})
    a, _ = agent(use(fix), say(""))
    reply = await a.handle(ctx, "54 ming edi")
    assert "45 000 so'm, taksi (transport), 12-dekabr → 54 000 so'm" in reply.text and await spent(ctx) == 45_000
    await a.handle(ctx, "ha")
    assert await spent(ctx) == 54_000


async def test_stale_card_is_refused_whole(ctx):
    """Karta turganda yozuv boshqa joyda o'zgardi: kartadagi boshqa yozuv ham saqlanmaydi."""
    e = await finance.add_expense(ctx, 45_000, "transport")
    a, _ = agent(use(("add_expense", {"amount": 7, "category": "ovqat"}),
                     ("update_record", {"kind": "expense", "record_id": e["id"], "changes": {"amount": 54_000}})), say(""))
    reply = await a.handle(ctx, "x")
    await records.update(replace(ctx, source="ilova"), "expense", e["id"], {"amount": 1000})
    answer = await a.decide(ctx, "save", reply.confirmations[0].token)
    assert "Saqlanmadi" in answer.text and await spent(ctx) == 1000
    assert await pending.list_cards(ctx) == []


async def test_bad_values_never_reach_a_card(ctx, other):
    p = (await projects.create_project(other, client_name="Aziz", type="to'y"))["project"]["id"]
    a, client = agent(use(("add_expense", {"amount": 0, "category": "ovqat"}),
                          ("add_payment", {"project_id": p, "amount": 5}),
                          ("add_expense", {"amount": 5, "category": "ovqat", "spent_on": "2027-01-01"}),
                          ("create_project", {"type": "klip", "client_name": "Olim", "advance": -5})), say("Xato"))
    reply = await a.handle(ctx, "x")
    assert all(r["is_error"] for r in client.results()) and reply.confirmations == []
    assert await records.get_recent(ctx) == []  # avansi noto'g'ri loyiha ham yaratilmagan


async def test_overpaid_counts_everything_on_the_card(ctx):
    p = (await projects.create_project(ctx, client_name="Aziz", type="to'y", price=1000))["project"]["id"]
    pay = ("add_payment", {"project_id": p, "amount": 600})
    a, client = agent(use(pay, pay), say("Ortiqcha"))
    await a.handle(ctx, "x")
    first, second = [json.loads(r["content"]) for r in client.results()]
    assert (first["debt_after"], second["overpaid"]) == (400, 200)
    assert "ortiq to'langan" in (await a.handle(ctx, "ha")).text


async def test_card_and_delete_question_together(db, ctx):
    e = await finance.add_expense(ctx, 1000, "ovqat")
    stand, keys = await ask(db, use(TAXI, ("delete_record", {"kind": "expense", "record_id": e["id"]})), say(""))
    assert {"Ha, o'chir", "✅ Saqlash"} <= set(keys)
    await stand.text("o'chir")  # faqat o'chirishga tegishli
    assert await spent(ctx) == 0 and len(await pending.list_cards(ctx)) == 1


async def test_card_token_cannot_confirm_a_delete(ctx):
    a, _ = agent(use(TAXI), say(""))
    token = (await a.handle(ctx, "x")).confirmations[0].token
    with pytest.raises(NotFound):
        await records.confirm_delete(ctx, token)
    assert not await records.cancel_delete(ctx, token) and len(await pending.list_cards(ctx)) == 1


async def test_revise_rules(ctx, other):
    a, _ = agent(use(TAXI), say(""))
    await a.handle(ctx, "x")
    card = (await pending.list_cards(ctx))[0]["id"]
    with pytest.raises(NotFound):
        await pending.revise_card(other, card, 1, remove=True)
    for bad in ({"item": 2, "remove": True}, {"item": 1}, {"item": 1, "changes": {"amount": -1}}):
        with pytest.raises(InvalidInput):
            await pending.revise_card(ctx, card, **bad)
    assert await pending.revise_card(ctx, card, 1, remove=True) is None
    assert await pending.list_cards(ctx) == []


# --- qaytarib olish ---


async def run(ctx, *calls):
    a, client = agent(use(*calls), say("✅"))
    reply = await a.handle(ctx, "x")
    assert not any(r["is_error"] for r in client.results()), client.results()
    undo = [c for c in reply.confirmations if c.kind == "undo"]
    return a, undo[0].token if undo else None


async def test_undo_button_removes_the_new_task(db, ctx):
    stand, keys = await ask(db, use(("add_task", {"title": "Montaj"})), say("✅ Yozdim"), text="montaj qilish")
    assert list(keys) == ["↩️ Bekor qilish"] and len(await planner.list_tasks(ctx)) == 1
    await stand.press(keys["↩️ Bekor qilish"])
    assert await planner.list_tasks(ctx) == [] and "Vazifa #1: Montaj" in stand.telegram.texts[-1]
    await stand.press(keys["↩️ Bekor qilish"])
    assert "Bekor qilinmadi" in stand.telegram.texts[-1]


async def test_undo_restores_every_kind_of_change(ctx):
    p = (await projects.create_project(ctx, client_name="Aziz", type="to'y", location="Chilonzor"))["project"]["id"]
    task = (await planner.add_task(ctx, "Albom"))["id"]
    reminder = await planner.set_reminder(ctx, "Dori", "2026-12-13 10:00")
    await planner.save_template(ctx, "Narx", "eski matn")
    camera = (await assets.add_equipment(ctx, "Sony", "kamera", status="ta'mirda", holder="Usta"))["id"]

    async def state():
        full = await projects.get_project(ctx, p)
        rows = [full, *full.pop("history"), *await clients.find_clients(ctx), *await planner.list_tasks(ctx, include_done=True),
                *await planner.list_reminders(ctx), *await planner.list_templates(ctx), *await assets.list_equipment(ctx)]
        return [{k: v for k, v in row.items() if k != "updated_at"} for row in rows]

    before = await state()
    a, token = await run(
        ctx,
        ("set_project_status", {"project_id": p, "status": "topshirildi"}),
        ("update_project", {"project_id": p, "location": None, "price": 5}),
        ("complete_task", {"task_id": task}),
        ("cancel_reminder", {"reminder_id": reminder["id"]}),
        ("save_template", {"name": "Narx", "body": "yangi"}),
        ("update_equipment", {"equipment_id": camera, "status": "mavjud"}),
        ("add_client", {"name": "Sardor"}),
        ("create_project", {"client_name": "Aziz", "type": "klip", "client_phone": "90"}),
        ("add_file_record", {"project_id": p, "disk": "T7"}),
    )
    assert await state() != before
    assert "Bekor qilindi" in (await a.decide(ctx, "undo", token)).text
    assert await state() == before
    assert (await audit.recent(ctx, 1))[0]["action"] == "bekor qilindi"


async def test_undo_refuses_after_a_later_change(ctx):
    task = (await planner.add_task(ctx, "Albom"))["id"]
    _, token = await run(ctx, ("complete_task", {"task_id": task}))
    await records.update(ctx, "task", task, {"title": "Albom 2"})
    with pytest.raises(Conflict):
        await pending.undo(ctx, token)
    assert (await planner.list_tasks(ctx, include_done=True))[0]["done_at"]


async def test_undo_never_deletes_money(ctx):
    a, token = await run(ctx, ("create_project", {"client_name": "Aziz", "type": "to'y", "advance": 500}))
    card = (await pending.list_cards(ctx))[0]["token"]
    await a.decide(ctx, "save", card)
    assert "keyin yozuvlar" in (await a.decide(ctx, "undo", token)).text
    assert (await projects.get_project(ctx, 1))["paid"] == 500


async def test_undone_project_takes_its_card_down_with_a_clear_text(ctx):
    a, token = await run(ctx, ("create_project", {"client_name": "Aziz", "type": "to'y", "advance": 500}))
    await a.decide(ctx, "undo", token)
    assert await clients.find_clients(ctx) == []
    answer = await a.decide(ctx, "save", (await pending.list_cards(ctx))[0]["token"])
    assert "topilmadi" in answer.text and await pending.list_cards(ctx) == []


async def test_undo_expires_and_is_private(ctx, other):
    _, token = await run(ctx, ("add_task", {"title": "x"}))
    for who in (other, later(ctx, hours=24)):
        with pytest.raises(NotFound):
            await pending.undo(who, token)


async def test_no_undo_for_reading_or_failed_tools(ctx):
    _, token = await run(ctx, ("list_tasks", {}), ("update_settings", {"name": "Ali"}))
    assert token is None
    a, _ = agent(use(("complete_task", {"task_id": 99})), say("Topilmadi"))
    assert (await a.handle(ctx, "x")).confirmations == []


# --- migratsiya ---


def test_waiting_deletes_survive_the_migration(empty_url, tmp_path, monkeypatch):
    """0002 dagi bazada kutib turgan o'chirish so'rovi 0003 dan keyin ham ishlaydi."""
    from alembic import command

    from db import migrate as module

    real = command.upgrade
    monkeypatch.setattr(module.command, "upgrade", lambda config, _: real(config, "0002"))
    migrate(empty_url, tmp_path, NOW)
    with psycopg.connect(empty_url) as conn:
        conn.execute("INSERT INTO users (id, name, tz, created_at) VALUES (1, 'Ali', 'Asia/Tashkent', 'x')")
        conn.execute("INSERT INTO expenses (user_id, amount, category, spent_on, created_at) VALUES (1, 45000, 'ovqat', '2026-12-12', 'x')")
        conn.execute("INSERT INTO pending_actions VALUES ('tok', 1, 'expense', 1, 'Harajat #1', 'x', '2026-12-12T11:00:00.000000+00:00')")
    monkeypatch.undo()
    migrate(empty_url, tmp_path, NOW)

    async def check():
        from db.database import Database
        async with Database(empty_url) as db:
            ctx = await users.open_context(db, 1, NOW)
            assert (await users.get_settings(ctx))["modules"]["finance"] and await spent(ctx) == 45_000
            await records.confirm_delete(ctx, "tok")
            assert await spent(ctx) == 0

    asyncio.run(check())
