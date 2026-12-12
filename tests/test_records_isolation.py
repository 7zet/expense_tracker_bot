
import pytest

from db import crud
from db.database import IntegrityError
from services import assets, clients, fields, finance, planner, projects, records
from services.errors import InvalidInput, NotFound
from tests.conftest import later


async def fill(ctx):
    """Har bir turdan bittadan yozuv: {tur: id}."""
    r = await projects.create_project(
        ctx, client_name="Aziz", type="to'y", price=5_000_000, advance=1_000_000,
        shoot_date="2026-12-13", deadline="2026-12-14",
    )
    pid = r["project"]["id"]
    return {
        "client": r["project"]["client_id"],
        "project": pid,
        "payment": r["payment_id"],
        "expense": (await finance.add_expense(ctx, 45_000, "transport", project_id=pid))["id"],
        "equipment": (await assets.add_equipment(ctx, "Sony", "kamera"))["id"],
        "file": (await assets.add_file_record(ctx, pid, "T7"))["id"],
        "template": (await planner.save_template(ctx, "Narx", "matn"))["id"],
        "task": (await planner.add_task(ctx, "Montaj", project_id=pid))["id"],
        "reminder": (await planner.set_reminder(ctx, "Eslat", "2026-12-13 10:00"))["id"],
    }


async def test_fix_last_expense(ctx):
    await finance.add_expense(ctx, 45_000, "transport", description="taksi")
    last = (await records.get_recent(ctx, 1))[0]
    assert last["kind"] == "expense" and "45 000 so'm, taksi" in last["description"]
    assert (await records.update(ctx, "expense", last["id"], {"amount": 54_000}))["amount"] == 54_000


async def test_update_rules(ctx):
    e = await finance.add_expense(ctx, 1000, "ovqat", description="non")
    assert (await records.update(ctx, "expense", e["id"], {"description": None}))["description"] is None
    for bad in ({}, {"amount": None}, {"amount": -1}, {"created_at": "x"}, {"user_id": 2}):
        with pytest.raises(InvalidInput):
            await records.update(ctx, "expense", e["id"], bad)


async def test_recent_order(ctx):
    await fill(ctx)
    await finance.add_expense(later(ctx, minutes=1), 7_000, "ovqat")
    rows = await records.get_recent(ctx, 50)
    assert len(rows) == len(fields.KINDS) + 1
    assert "7 000" in rows[0]["description"]


async def test_delete_needs_confirmation(ctx, other):
    e = await finance.add_expense(ctx, 45_000, "transport")
    req = await records.request_delete(ctx, "expense", e["id"])
    assert "45 000 so'm" in req["description"]
    assert len(await records.get_recent(ctx)) == 1
    with pytest.raises(NotFound):
        await records.confirm_delete(other, req["token"])
    await records.confirm_delete(ctx, req["token"])
    assert await records.get_recent(ctx) == []
    with pytest.raises(NotFound):
        await records.confirm_delete(ctx, req["token"])


async def test_delete_cancel_and_expiry(ctx):
    e = await finance.add_expense(ctx, 45_000, "transport")
    req = await records.request_delete(ctx, "expense", e["id"])
    assert len(await records.pending_deletes(ctx)) == 1
    assert await records.cancel_delete(ctx, req["token"])
    with pytest.raises(NotFound):
        await records.confirm_delete(ctx, req["token"])
    req = await records.request_delete(ctx, "expense", e["id"])
    with pytest.raises(NotFound):
        await records.confirm_delete(later(ctx, minutes=15), req["token"])
    assert len(await records.get_recent(ctx)) == 1


async def test_delete_project_keeps_expenses_and_tasks(ctx):
    ids = await fill(ctx)
    with pytest.raises(InvalidInput):
        await records.request_delete(ctx, "client", ids["client"])
    req = await records.request_delete(ctx, "project", ids["project"])
    for part in ("1 ta to'lov", "1 ta fayl", "1 ta harajat", "1 ta vazifa"):
        assert part in req["description"]
    await records.confirm_delete(ctx, req["token"])
    left = {r["kind"] for r in await records.get_recent(ctx, 50)}
    assert left == {"client", "expense", "equipment", "template", "task", "reminder"}
    assert (await planner.list_tasks(ctx))[0]["project_id"] is None
    req = await records.request_delete(ctx, "client", ids["client"])
    await records.confirm_delete(ctx, req["token"])


async def test_every_kind_is_hidden_from_other_user(ctx, other):
    ids = await fill(ctx)
    assert set(ids) == set(fields.KINDS)
    for kind, record_id in ids.items():
        with pytest.raises(NotFound):
            await records.update(other, kind, record_id, {next(iter(fields.KINDS[kind].fields)): None}
                                 if kind in ("expense", "task") else {"notes": "x"}
                                 if "notes" in fields.KINDS[kind].fields else
                                 {"disk": "x"} if kind == "file" else
                                 {"body": "x"} if kind == "template" else {"text": "x"})
        with pytest.raises(NotFound):
            await records.request_delete(other, kind, record_id)


async def test_other_user_reads_nothing(ctx, other):
    ids = await fill(ctx)
    for rows in (
        await clients.find_clients(other), await projects.find_projects(other),
        await projects.get_schedule(other, "2026-01-01", "2027-01-01"),
        await projects.get_deadlines(other), await assets.list_equipment(other),
        await assets.find_files(other), await planner.list_templates(other),
        await planner.list_tasks(other), await planner.list_reminders(other),
        await records.get_recent(other), (await finance.get_debts(other))["debts"],
    ):
        assert rows == []
    s = await finance.get_summary(other, "2026-01-01", "2026-12-31")
    assert (s["income"], s["expense"]) == (0, 0)
    for call in (
        projects.get_project(other, ids["project"]),
        clients.get_client_history(other, ids["client"]),
        finance.draft_debt_message(other, ids["project"]),
        planner.get_template(other, "Narx"),
        planner.complete_task(other, ids["task"]),
        planner.cancel_reminder(other, ids["reminder"]),
        projects.set_project_status(other, ids["project"], "montajda"),
    ):
        with pytest.raises(NotFound):
            await call


async def test_cannot_link_to_other_users_records(ctx, other):
    ids = await fill(ctx)
    mine = await finance.add_expense(other, 1000, "ovqat")
    for call in (
        finance.add_payment(other, ids["project"], 1000),
        finance.add_expense(other, 1000, "ovqat", project_id=ids["project"]),
        assets.add_file_record(other, ids["project"], "T7"),
        planner.add_task(other, "x", project_id=ids["project"]),
        projects.create_project(other, client_id=ids["client"], type="klip"),
        records.update(other, "expense", mine["id"], {"project_id": ids["project"]}),
    ):
        with pytest.raises(NotFound):
            await call


async def test_database_itself_blocks_cross_user_link(ctx, other):
    ids = await fill(ctx)
    with pytest.raises(IntegrityError):
        async with ctx.db.transaction() as conn:
            await crud.insert(conn, "payments", other.user_id, {
                "project_id": ids["project"], "amount": 1, "paid_on": "2026-12-12",
                "created_at": ctx.stamp})
