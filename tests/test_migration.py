import sqlite3
from pathlib import Path

import psycopg
import pytest

from db.database import Database
from db.migrate import migrate
from scripts.import_sqlite import TABLES, load, read
from services import finance, planner, projects, users
from tests.conftest import NOW
from tests.test_scheduler import Robot

SCHEMA = (Path(__file__).parent / "fixtures" / "sqlite_v1.sql").read_text(encoding="utf-8")
AT = "2026-12-12T09:00:00.000000+00:00"
OLD = f"""
INSERT INTO users VALUES (111, 'Ali', 'Asia/Tashkent', '07:30', 1, '2026-12-01T00:00:00.000000+00:00'),
                         (7000000222, NULL, 'Asia/Dubai', '08:00', 0, '{AT}');
INSERT INTO clients VALUES (3, 111, 'Aziz aka', '90 123', NULL, '{AT}'), (9, 7000000222, 'Нодира', NULL, 'izoh', '{AT}');
INSERT INTO projects VALUES
  (5, 111, 3, 'Aziz to''yi', 'to''y', 'topshirildi', '2026-12-01', '10:00', 'Navro''z', 5000000, NULL, NULL, '{AT}'),
  (8, 7000000222, 9, 'Klip', 'klip', 'yangi', NULL, NULL, NULL, NULL, '2026-12-20', NULL, '{AT}');
INSERT INTO project_status_history VALUES (1, 111, 5, NULL, 'yangi', '2026-11-20', '{AT}'),
  (2, 111, 5, 'yangi', 'topshirildi', '2026-12-05', '{AT}');
INSERT INTO payments VALUES (2, 111, 5, 1500000, '2026-12-01', 'naqd', 'avans', '{AT}'),
  (4, 111, 5, 1000000, '2026-12-05', NULL, NULL, '{AT}'), (6, 7000000222, 8, 700000, '2026-12-06', NULL, NULL, '{AT}');
INSERT INTO expenses VALUES (12, 111, 5, 45000, 'transport', 'taksi', '2026-12-02', '{AT}'),
  (15, 111, NULL, 180000, 'texnika', NULL, '2026-12-03', '{AT}');
INSERT INTO equipment VALUES (1, 111, 'Sony', 'kamera', NULL, 30000000, 'mavjud', NULL, NULL, NULL, '{AT}');
INSERT INTO file_records VALUES (1, 111, 5, 'T7', '/toy', 120.5, 1, NULL, '{AT}');
INSERT INTO templates VALUES (1, 111, 'Narxlar', 'narxlar', 'To''y {{summa}}', '{AT}');
INSERT INTO tasks VALUES (1, 111, 5, 'Albom', '2026-12-12', NULL, '{AT}');
INSERT INTO reminders VALUES (1, 111, 'Dori', '2026-12-12T11:00:00.000000+00:00', NULL, '{AT}');
INSERT INTO messages VALUES (30, 111, 'salom', 'Salom! 🎬', '{AT}');
INSERT INTO pending_actions VALUES ('tok', 111, 'expense', 12, 'Harajat #12', '{AT}', '{AT}');
INSERT INTO sent_notifications VALUES (111, 'brief:2026-12-12', '{AT}'), (111, 'debt:5', '{AT}');
"""


@pytest.fixture
def old(tmp_path):
    path = tmp_path / "bot.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(SCHEMA + "CREATE TABLE schema_version (version INTEGER PRIMARY KEY);"
                           "INSERT INTO schema_version VALUES (1);" + OLD)
    conn.close()
    return path


def test_every_table_is_imported(old):
    with sqlite3.connect(old) as conn:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert names - {"schema_version", "sqlite_sequence"} == set(TABLES)


async def test_import_keeps_every_record_sum_and_id(old, empty_url, tmp_path):
    migrate(empty_url, tmp_path, NOW)
    report = load(empty_url, read(old))
    assert "payments: 3 ta, summa 3200000" in report and "expenses: 2 ta, summa 225000" in report
    async with Database(empty_url) as db:
        ctx, dubai = (c for c, _ in await users.all_contexts(db, NOW))
        project = await projects.get_project(ctx, 5)
        assert (project["paid"], project["debt"], project["spent"]) == (2_500_000, 2_500_000, 45_000)
        assert project["delivered_on"] == "2026-12-05" and len(project["history"]) == 2
        assert dubai.user_id == 7000000222 and (await finance.get_debts(dubai))["total"] == 0
        # Yangi yozuvlar eski ID'lardan keyin davom etadi
        assert (await finance.add_expense(ctx, 1000, "ovqat"))["id"] == 16
        assert (await planner.add_task(ctx, "Yangi"))["id"] == 2

        robot = Robot(db)
        assert await robot.at("2026-12-12 08:00") == []  # bugungi brif eski botda yuborilgan
        assert await robot.at("2026-12-12 16:00") == ["⏰ Dori"]  # eslatma yo'qolmagan


def test_import_refuses_non_empty_target_and_foreign_file(old, empty_url, tmp_path):
    migrate(empty_url, tmp_path, NOW)
    data = read(old)
    load(empty_url, data)
    with pytest.raises(ValueError, match="bo'sh emas"):
        load(empty_url, data)
    other = tmp_path / "x.db"
    other.write_bytes(b"boshqa narsa" * 500)
    with pytest.raises(ValueError):
        read(other)


def test_broken_import_writes_nothing(old, empty_url, tmp_path):
    migrate(empty_url, tmp_path, NOW)
    data = read(old)
    columns, rows = data["payments"]
    data["payments"] = (columns, [*rows, (99, 111, 777, 5, "2026-12-01", None, None, AT)])  # yo'q loyiha
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        load(empty_url, data)
    with psycopg.connect(empty_url) as conn:
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone() == (0,)


def test_migrate_is_repeatable_and_backs_up_first(empty_url, tmp_path, monkeypatch):
    folder = tmp_path / "nusxa"
    assert migrate(empty_url, folder, NOW) == migrate(empty_url, folder, NOW)
    assert not folder.exists()  # yangi bazada nusxa olinadigan narsa yo'q

    # Keyingi migratsiya yiqilsa: nusxa olingan, sxema esa avvalgi holatida
    versions = tmp_path / "migrations" / "versions"
    versions.mkdir(parents=True)
    source = Path("db/migrations")
    for name in ("env.py", "versions/0001_boshlangich.py", "versions/0002_ilova.py",
                 "versions/0003_tasdiq_va_modullar.py", "versions/0004_qongiroqlar.py"):
        (tmp_path / "migrations" / name).write_text((source / name).read_text())
    (versions / "0005_x.py").write_text(
        "from alembic import op\nrevision = '0005'\ndown_revision = '0004'\n"
        "def upgrade():\n    op.execute('CREATE TABLE half (id int)')\n    op.execute('SELECT nonsense')\n")
    monkeypatch.setattr("db.migrate.__file__", str(tmp_path / "migrate.py"))
    with pytest.raises(Exception, match="nonsense"):
        migrate(empty_url, folder, NOW)
    assert len(list(folder.glob("*.dump"))) == 1
    with psycopg.connect(empty_url) as conn:
        assert conn.execute("SELECT to_regclass('half'), version_num FROM alembic_version").fetchone() == (None, "0004")


def test_unflushed_records_in_wal_are_read(old):
    with sqlite3.connect(old) as writer:
        writer.execute("PRAGMA journal_mode = WAL")
        writer.execute("UPDATE clients SET name = 'Yangi ism' WHERE id = 3")
        writer.commit()
        assert old.with_name("bot.db-wal").stat().st_size
        assert "Yangi ism" in [row[2] for row in read(old)["clients"][1]]
    writer.close()
