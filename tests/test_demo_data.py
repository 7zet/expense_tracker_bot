from scripts.demo_data import ORDER, add, remove
from services import finance, planner, projects, records
from services.export import get_export_data


async def test_demo_data_is_added_and_removed_without_touching_own_records(ctx, other):
    own = await finance.add_expense(ctx, 5000, "ovqat", description="o'ziniki")
    ids = {kind: [] for kind in ORDER}
    await add(ctx, ids)
    assert len(await projects.find_projects(ctx)) == 20
    assert (await finance.get_debts(ctx))["count"] > 5
    assert len(await projects.get_schedule(ctx, "2026-12-13", "2026-12-13")) == 2
    assert await projects.find_projects(other) == []

    mine = await projects.create_project(ctx, client_name="Sklado", type="reklama", advance=1000)
    await remove(ctx, ids)
    assert [p["id"] for p in await projects.find_projects(ctx)] == [mine["project"]["id"]]
    assert [e["id"] for e in (await get_export_data(ctx))["expenses"]] == [own["id"]]
    assert await planner.list_tasks(ctx) == [] and await planner.list_reminders(ctx) == []
    assert {r["kind"] for r in await records.get_recent(ctx, 50)} == {"client", "project", "payment", "expense"}
