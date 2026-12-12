import pytest

from services import clients, finance, projects
from services.errors import Ambiguous, InvalidInput, NotFound
from tests.conftest import later


async def wedding(ctx, name="Aziz aka", **kw):
    kw = {"type": "to'y", "shoot_date": "2026-12-20", "price": 5_000_000, **kw}
    return await projects.create_project(ctx, client_name=name, **kw)


async def test_spec_example_creates_client_project_and_payment(ctx):
    r = await wedding(ctx, location="Chilonzor, Navro'z to'yxonasi", advance=1_500_000)
    p = r["project"]
    assert r["client_created"] and r["payment_id"] and r["conflicts"] == []
    assert (p["paid"], p["debt"], p["status"]) == (1_500_000, 3_500_000, "yangi")


async def test_existing_client_is_reused(ctx):
    first = await wedding(ctx)
    second = await wedding(ctx, "АЗИЗ", shoot_date="2026-12-25")
    assert not second["client_created"]
    assert second["project"]["client_id"] == first["project"]["client_id"]


async def test_similar_client_asks_and_rolls_back(ctx):
    await clients.add_client(ctx, "Aziz Karimov")
    with pytest.raises(Ambiguous) as error:
        await wedding(ctx, "Aziz")
    assert [c["name"] for c in error.value.candidates] == ["Aziz Karimov"]
    assert await projects.find_projects(ctx) == []
    assert (await wedding(ctx, "Aziz", new_client=True))["client_created"]


async def test_two_clients_with_same_name_are_ambiguous(ctx):
    await clients.add_client(ctx, "Aziz")
    await clients.add_client(ctx, "Aziz", force_new=True)
    with pytest.raises(Ambiguous) as error:
        await clients.add_client(ctx, "Aziz aka")
    assert len(error.value.candidates) == 2


async def test_invalid_advance_rolls_everything_back(ctx):
    with pytest.raises(InvalidInput):
        await wedding(ctx, advance=-1)
    assert await clients.find_clients(ctx) == []
    assert await projects.find_projects(ctx) == []


async def test_add_client_fills_missing_phone_only(ctx):
    assert (await clients.add_client(ctx, "Aziz", notes="doimiy"))["notes"] == "doimiy"
    assert (await clients.add_client(ctx, "Aziz", phone="+998 90 123-45-67"))["phone"]
    again = await clients.add_client(ctx, "Aziz", phone="111")
    assert again["phone"] == "+998 90 123-45-67" and not again["created"]
    assert len(await clients.find_clients(ctx, "901234567")) == 1


async def test_client_history(ctx):
    a = await wedding(ctx, advance=1_000_000)
    await wedding(ctx, type="reklama", shoot_date="2026-12-28", price=2_000_000, advance=2_000_000)
    h = await clients.get_client_history(ctx, a["project"]["client_id"])
    assert (len(h["projects"]), h["total_paid"], h["total_debt"]) == (2, 3_000_000, 4_000_000)


async def test_conflict_warns_but_saves(ctx):
    first = await wedding(ctx)
    second = await wedding(ctx, "Sardor")
    assert [c["id"] for c in second["conflicts"]] == [first["project"]["id"]]
    assert len(await projects.find_projects(ctx)) == 2


async def test_conflict_on_reschedule_and_not_with_cancelled(ctx):
    first = (await wedding(ctx))["project"]["id"]
    second = (await wedding(ctx, "Sardor", shoot_date="2026-12-21"))["project"]["id"]
    moved = await projects.update_project(ctx, second, {"shoot_date": "2026-12-20"})
    assert [c["id"] for c in moved["conflicts"]] == [first]
    await projects.set_project_status(ctx, first, "bekor qilindi")
    assert (await wedding(ctx, "Olim", shoot_date="2026-12-20"))["conflicts"][0]["id"] == second


async def test_status_history(ctx):
    pid = (await wedding(ctx))["project"]["id"]
    await projects.set_project_status(ctx, pid, "montajda")
    await projects.set_project_status(ctx, pid, "montajda")  # takror yozilmaydi
    p = await projects.set_project_status(ctx, pid, "topshirildi", changed_on="2026-12-11")
    assert p["delivered_on"] == "2026-12-11"
    history = (await projects.get_project(ctx, pid))["history"]
    assert [h["to_status"] for h in history] == ["yangi", "montajda", "topshirildi"]
    assert (await projects.set_project_status(ctx, pid, "tuzatish"))["delivered_on"] is None
    with pytest.raises(InvalidInput):
        await projects.set_project_status(ctx, pid, "uchib ketdi")


async def test_status_not_editable_through_update(ctx):
    pid = (await wedding(ctx))["project"]["id"]
    with pytest.raises(InvalidInput):
        await projects.update_project(ctx, pid, {"status": "topshirildi"})


async def test_find_projects(ctx):
    pid = (await wedding(ctx))["project"]["id"]
    await wedding(ctx, "Sardor", type="klip")
    assert [p["id"] for p in await projects.find_projects(ctx, "Azizning to'yi")] == [pid]
    assert len(await projects.find_projects(ctx, type="klip")) == 1
    await projects.set_project_status(ctx, pid, "topshirildi")
    assert len(await projects.find_projects(ctx, active_only=True)) == 1


async def test_schedule_order_and_bounds(ctx):
    await wedding(ctx, "A", shoot_time="18:00")
    await wedding(ctx, "B", shoot_time="9:00")
    await wedding(ctx, "C", shoot_date="2026-12-21")
    names = [p["client_name"] for p in await projects.get_schedule(ctx, "2026-12-20", "2026-12-20")]
    assert names == ["B", "A"]
    with pytest.raises(InvalidInput):
        await projects.get_schedule(ctx, "2026-12-21", "2026-12-20")


async def test_deadlines(ctx):
    for name, deadline in (("A", "2026-12-15"), ("B", "2026-12-10"), ("C", "2026-12-16")):
        await wedding(ctx, name, deadline=deadline)
    assert [p["days_left"] for p in await projects.get_deadlines(ctx)] == [-2, 3]
    assert len(await projects.get_deadlines(later(ctx, days=1))) == 3


async def test_project_profit(ctx):
    pid = (await wedding(ctx, advance=1_500_000))["project"]["id"]
    await finance.add_expense(ctx, 400_000, "transport", project_id=pid)
    p = await projects.get_project(ctx, pid)
    assert (p["profit"], p["cash_profit"]) == (4_600_000, 1_100_000)
    assert len(p["payments"]) == len(p["expenses"]) == 1


async def test_missing_project(ctx):
    with pytest.raises(NotFound):
        await projects.get_project(ctx, 999)
