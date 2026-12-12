from datetime import datetime
from io import BytesIO

import pytest
from openpyxl import load_workbook
from PIL import Image

from reports.build import excel_file, report_chart
from reports.charts import _label, _peaks
from services import assets, finance, projects
from services.text import compact_money
from tests.test_agent import agent as make_agent
from tests.test_agent import say, use
from tests.test_bot import Stand


async def fill(ctx):
    r = await projects.create_project(
        ctx, client_name="Aziz", client_phone="+998901234567", type="to'y", price=5_000_000, advance=1_500_000,
        shoot_date="2026-12-20", notes="=1+1\x07",
    )
    pid = r["project"]["id"]
    await finance.add_expense(ctx, 400_000, "transport", description="taksi", project_id=pid)
    await finance.add_expense(ctx, 90_000, "ovqat", spent_on="2026-12-01")
    await assets.add_equipment(ctx, "Sony A7 IV", "kamera", price=25_000_000)
    await assets.add_file_record(ctx, pid, "T7", size_gb=512.5, delete_after="2027-01-01")
    return pid


@pytest.mark.parametrize("amount,expected", [
    (0, "0"), (950, "950"), (180_000, "180 ming"), (1_500_000, "1,5 mln"), (999_960, "1 mln"),
    (2_000_000_000, "2 mlrd"), (-450_000, "-450 ming"),
])
def test_compact_money(amount, expected):
    assert compact_money(amount) == expected


@pytest.mark.parametrize("start,end", [
    ("2026-12-12", "2026-12-12"), ("2026-12-01", "2026-12-31"), ("2026-01-01", "2026-12-31"),
])
async def test_chart_is_a_readable_png(ctx, start, end):
    await fill(ctx)
    image = Image.open(BytesIO(await report_chart(ctx, start, end)))
    image.load()
    assert image.format == "PNG" and image.width == 1350 and len(image.getcolors(10**7)) > 10


async def test_chart_with_only_income_and_empty_period(ctx):
    assert await report_chart(ctx, "2026-12-01", "2026-12-31") is None
    await projects.create_project(ctx, client_name="A", type="klip", advance=1000)
    assert await report_chart(ctx, "2026-12-01", "2026-12-31")


def test_chart_labels():
    assert len({_label(f"2026-{m:02}", True) for m in range(1, 13)}) == 12
    assert _label("2026-12-05", False) == "5"
    flow = [{"income": 9, "expense": 5}, {"income": 0, "expense": 1}]
    assert _peaks(flow) == [("income", 0, 9)]  # chiqim yozuvi ko'k ustunga tushardi
    assert _peaks([{"income": 1, "expense": 5}]) == [("expense", 0, 5)]


def rows(sheet):
    header, *body = sheet.iter_rows(values_only=True)
    return [dict(zip(header, r, strict=True)) for r in body]


async def test_excel_contents(ctx, other):
    await fill(ctx)
    await finance.add_expense(other, 777, "ovqat", description="begona")
    book = load_workbook(BytesIO(await excel_file(ctx)))
    assert book.sheetnames == ["Loyihalar", "To'lovlar", "Harajatlar", "Qarzlar", "Texnika", "Fayllar"]
    for sheet in book:
        assert all(c.font.bold for c in sheet[1]) and sheet.freeze_panes == "A2"
    (p,) = rows(book["Loyihalar"])
    assert (p["Narxi"], p["To'langan"], p["Qarz"], p["Sof foyda"]) == (5_000_000, 1_500_000, 3_500_000, 4_600_000)
    assert p["S'yomka sanasi"] == datetime(2026, 12, 20)
    assert p["Izoh"] == "=1+1"
    note = next(c for c in book["Loyihalar"][2] if c.value == "=1+1")
    assert note.data_type == "s"
    expenses = rows(book["Harajatlar"])
    assert [(e["Summa"], e["Mijoz"]) for e in expenses] == [(90_000, None), (400_000, "Aziz")]
    assert rows(book["To'lovlar"])[0]["Mijoz"] == "Aziz"
    assert rows(book["Qarzlar"])[0]["Qarz"] == 3_500_000
    assert rows(book["Fayllar"])[0]["Zaxira nusxa"] == "yo'q"
    price = next(c for c in book["Texnika"][2] if c.value == 25_000_000)
    assert price.number_format == "#,##0"
    assert book["Texnika"].column_dimensions[price.column_letter].width >= len("25,000,000")


async def test_excel_note_stays_text_after_reload(ctx):
    await fill(ctx)
    book = load_workbook(BytesIO(await excel_file(ctx)), data_only=True)  # formula bo'lsa None qaytardi
    assert rows(book["Loyihalar"])[0]["Izoh"] == "=1+1"


async def test_empty_excel_has_headers(ctx):
    book = load_workbook(BytesIO(await excel_file(ctx)))
    assert all(sheet.max_row == 1 for sheet in book)


async def test_agent_attaches_files(ctx):
    await fill(ctx)
    a, client = make_agent(
        use(("make_report_chart", {"start": "2026-12-01", "end": "2026-12-12"}), ("export_excel", {})), say("Mana"))
    reply = await a.handle(ctx, "grafik va excel ber")
    assert [f.filename for f in reply.attachments] == ["hisobot_2026-12-01_2026-12-12.png", "videograf_2026-12-12.xlsx"]
    assert not any(r["is_error"] for r in client.results())


async def test_commands_send_files(db, ctx):
    stand = Stand(db)
    await stand.text("/hisobot")
    assert stand.telegram.named("SendPhoto") == []  # bo'sh oyda grafik yo'q, matn bor
    await finance.add_expense(ctx, 1000, "ovqat")
    await stand.text("/hisobot")
    await stand.text("/excel")
    assert stand.telegram.named("SendPhoto")[0].photo.data.startswith(b"\x89PNG")
    assert stand.telegram.named("SendDocument")[0].document.filename == "videograf_2026-12-12.xlsx"
