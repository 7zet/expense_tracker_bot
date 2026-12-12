from datetime import timedelta
from pathlib import Path

import pytest

from db.database import Database
from scripts.backup import KEEP, backup, restore
from services import finance
from services.users import open_context
from tests.conftest import NOW


async def test_backup_taken_while_db_is_open_can_be_restored(ctx):
    async with ctx.db.read() as open_connection:
        await open_connection.execute("SELECT * FROM users")
        await finance.add_expense(ctx, 45_000, "transport")
        copy = backup(ctx.db.path, NOW)
    assert [f.name for f in copy.parent.iterdir()] == ["bot_2026-12-12_15-00-00.db"]
    restored = await open_context(Database(copy), 1, NOW)
    assert (await finance.get_summary(restored, ctx.today, ctx.today))["expense"] == 45_000


async def test_only_recent_backups_are_kept(ctx):
    for day in range(KEEP + 3):
        last = backup(ctx.db.path, NOW + timedelta(days=day))
    files = sorted(last.parent.iterdir())
    assert len(files) == KEEP and files[-1] == last


def test_missing_database():
    with pytest.raises(FileNotFoundError):
        backup(Path("/yoq/bot.db"), NOW)


async def test_restore_returns_old_state_and_keeps_a_safety_copy(ctx):
    await finance.add_expense(ctx, 1000, "ovqat")
    copy = backup(ctx.db.path, NOW)
    await finance.add_expense(ctx, 500, "ovqat")
    safety = restore(ctx.db.path, copy, NOW + timedelta(minutes=1))
    totals = [
        (await finance.get_summary(await open_context(Database(p), 1, NOW), ctx.today, ctx.today))["expense"]
        for p in (ctx.db.path, safety)
    ]
    assert totals == [1000, 1500]


async def test_restore_rejects_foreign_file(ctx, tmp_path):
    await finance.add_expense(ctx, 1000, "ovqat")
    bad = tmp_path / "rasm.jpg"
    bad.write_bytes(b"bu baza emas" * 100)
    with pytest.raises(ValueError):
        restore(ctx.db.path, bad, NOW)
    assert (await finance.get_summary(ctx, ctx.today, ctx.today))["expense"] == 1000
