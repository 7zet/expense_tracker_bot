import shutil
from datetime import timedelta
from types import SimpleNamespace

import psycopg
import pytest

from db.backup import KEEP, backup, restore
from db.database import Database
from db.migrate import migrate
from services import finance
from services.users import open_context
from tests.conftest import NOW
from tests.test_bot import Stand

pytestmark = pytest.mark.skipif(not shutil.which("pg_dump"), reason="pg_dump o'rnatilmagan")


@pytest.fixture
def url(empty_url, tmp_path):
    migrate(empty_url, tmp_path, NOW)
    return empty_url


async def spend(url, amount=0) -> int:
    """Harajat qo'shadi va jami harajatni qaytaradi."""
    async with Database(url) as db:
        ctx = await open_context(db, 1, NOW)
        if amount:
            await finance.add_expense(ctx, amount, "ovqat")
        return (await finance.get_summary(ctx, ctx.today, ctx.today))["expense"]


async def test_restore_returns_old_state_and_keeps_a_safety_copy(url, tmp_path):
    await spend(url, 1000)
    copy = backup(url, tmp_path, NOW)
    await spend(url, 500)
    safety = restore(url, tmp_path, copy, NOW + timedelta(minutes=1))
    assert await spend(url) == 1000
    restore(url, tmp_path, safety, NOW + timedelta(minutes=2))
    assert await spend(url, 1) == 1501  # yangi ID'lar ham to'g'ri davom etadi


async def test_restore_refuses_while_bot_is_running(url, tmp_path):
    await spend(url, 1000)
    copy = backup(url, tmp_path, NOW)
    await spend(url, 500)
    with psycopg.connect(url), pytest.raises(ValueError, match="to'xtating"):
        restore(url, tmp_path, copy, NOW + timedelta(minutes=1))
    assert await spend(url) == 1500


async def test_restore_rejects_foreign_file(url, tmp_path):
    await spend(url, 1000)
    bad = tmp_path / "rasm.jpg"
    bad.write_bytes(b"bu baza emas" * 100)
    with pytest.raises(ValueError):
        restore(url, tmp_path, bad, NOW)
    with pytest.raises(FileNotFoundError):
        restore(url, tmp_path, tmp_path / "yoq.dump", NOW)
    assert await spend(url) == 1000


def test_only_recent_backups_are_kept(url, tmp_path):
    folder = tmp_path / "nusxalar"
    for day in range(KEEP + 2):
        last = backup(url, folder, NOW + timedelta(days=day))
    files = sorted(folder.iterdir())
    assert len(files) == KEEP and files[-1] == last


def test_failed_backup_leaves_no_file(tmp_path):
    with pytest.raises(RuntimeError):
        backup("postgresql://x:y@127.0.0.1:1/yoq", tmp_path, NOW)
    assert list(tmp_path.iterdir()) == []


async def test_backup_command_only_for_owner(db, migrated, tmp_path):
    config = SimpleNamespace(owner_id=1, database_url=migrated, backup_dir=tmp_path)
    stand = Stand(db, config=config)
    await stand.text("/backup")
    (sent,) = stand.telegram.named("SendDocument")
    assert sent.document.data.startswith(b"PGDMP")
    config.owner_id = None
    await stand.text("/backup")
    assert len(stand.telegram.named("SendDocument")) == 1 and "egasi" in stand.telegram.texts[-1]
