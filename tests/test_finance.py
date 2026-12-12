import pytest

from services import finance, projects
from services.errors import InvalidInput, NotFound


async def project(ctx, name="Aziz", price=5_000_000, type="to'y", **kw):
    r = await projects.create_project(ctx, client_name=name, type=type, price=price, **kw)
    return r["project"]["id"]


async def test_expense_defaults_to_today(ctx):
    row = await finance.add_expense(ctx, 45_000, "transport", description="taksi")
    assert (row["amount"], row["spent_on"]) == (45_000, "2026-12-12")


async def test_expense_validation(ctx):
    with pytest.raises(InvalidInput):
        await finance.add_expense(ctx, 1000, "sayohat")
    with pytest.raises(InvalidInput):
        await finance.add_expense(ctx, 1000, "ovqat", spent_on="2026-12-13")
    with pytest.raises(NotFound):
        await finance.add_expense(ctx, 1000, "ovqat", project_id=77)


async def test_debt_goes_down_with_payments(ctx):
    pid = await project(ctx, advance=1_500_000)
    assert (await finance.get_debts(ctx))["total"] == 3_500_000
    r = await finance.add_payment(ctx, pid, 3_500_000, method="karta")
    assert (r["project"]["debt"], r["overpaid"]) == (0, 0)
    assert await finance.get_debts(ctx) == {"total": 0, "count": 0, "debts": []}
    assert (await finance.add_payment(ctx, pid, 100))["overpaid"] == 100


async def test_debts_order_delivery_days_and_exclusions(ctx):
    small = await project(ctx, "A", 1_000_000)
    big = await project(ctx, "B", 2_000_000)
    cancelled = await project(ctx, "C", 9_000_000, advance=500_000)
    await project(ctx, "D", None)
    await projects.set_project_status(ctx, small, "topshirildi", changed_on="2026-12-05")
    await projects.set_project_status(ctx, cancelled, "bekor qilindi")
    r = await finance.get_debts(ctx)
    assert [(d["project_id"], d["days_since_delivery"]) for d in r["debts"]] == [(big, None), (small, 7)]
    assert r["total"] == 3_000_000
    # bekor qilingan loyihaning avansi kirimda qoladi
    assert (await finance.get_summary(ctx, ctx.today, ctx.today))["income"] == 500_000


async def test_debt_message(ctx):
    pid = await project(ctx, advance=1_500_000, shoot_date="2026-12-20")
    text = await finance.draft_debt_message(ctx, pid)
    for part in ("Aziz", "20-dekabr", "5 000 000 so'm", "1 500 000 so'm", "3 500 000 so'm"):
        assert part in text
    await finance.add_payment(ctx, pid, 3_500_000)
    with pytest.raises(InvalidInput):
        await finance.draft_debt_message(ctx, pid)


async def test_summary_numbers(ctx):
    a = await project(ctx, "Aziz", advance=1_500_000)
    b = await project(ctx, "Sardor", 3_000_000, "reklama")
    await finance.add_payment(ctx, b, 2_000_000, paid_on="2026-12-01")
    await finance.add_payment(ctx, b, 700_000, paid_on="2026-11-30")  # davrdan tashqarida
    await finance.add_expense(ctx, 300_000, "transport", project_id=a)
    await finance.add_expense(ctx, 100_000, "transport")
    await finance.add_expense(ctx, 50_000, "ovqat", project_id=b, spent_on="2026-12-02")
    s = await finance.get_summary(ctx, "2026-12-01", "2026-12-31")
    assert (s["income"], s["expense"], s["net"]) == (3_500_000, 450_000, 3_050_000)
    assert [(c["category"], c["amount"], c["count"]) for c in s["expenses_by_category"]] == [
        ("transport", 400_000, 2), ("ovqat", 50_000, 1),
    ]
    assert [(t["type"], t["income"], t["expense"], t["profit"], t["projects"]) for t in s["by_project_type"]] == [
        ("reklama", 2_000_000, 50_000, 1_950_000, 1), ("to'y", 1_500_000, 300_000, 1_200_000, 1),
    ]
    assert [(c["name"], c["amount"]) for c in s["top_clients"]] == [("Sardor", 2_000_000), ("Aziz", 1_500_000)]


async def test_empty_summary_is_zero(ctx):
    s = await finance.get_summary(ctx, "2026-01-01", "2026-01-31")
    assert (s["income"], s["expense"], s["net"], s["top_clients"]) == (0, 0, 0, [])


async def test_cash_flow_fills_gaps(ctx):
    pid = await project(ctx)
    await finance.add_payment(ctx, pid, 100, paid_on="2026-10-31")
    await finance.add_expense(ctx, 40, "ovqat", spent_on="2026-12-12")
    months = await finance.get_cash_flow(ctx, "2026-10-31", "2026-12-31", by="month")
    assert [(m["period"], m["income"], m["expense"]) for m in months] == [
        ("2026-10", 100, 0), ("2026-11", 0, 0), ("2026-12", 0, 40),
    ]
    days = await finance.get_cash_flow(ctx, "2026-12-10", "2026-12-12")
    assert [d["expense"] for d in days] == [0, 0, 40]
