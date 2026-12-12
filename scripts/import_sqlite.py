"""Eski SQLite bazani (bot.db) PostgreSQL'ga ko'chirish:

    python -m scripts.import_sqlite data/bot.db

Faqat bo'sh bazaga ko'chiradi. ID'lar saqlanadi. Oxirida har bir jadval va har bir
foydalanuvchining summalari solishtiriladi; farq chiqsa, hech narsa yozilmaydi.
Eski fayl faqat o'qiladi, u o'z joyida qoladi."""

import shutil
import sqlite3
import sys
import tempfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

import psycopg
from psycopg import sql

from config import load_config
from db.migrate import migrate

# Bog'liqlik tartibida: avval ota jadvallar
TABLES = (
    "users", "clients", "projects", "project_status_history", "payments", "expenses", "equipment",
    "file_records", "templates", "tasks", "reminders", "messages", "pending_actions", "sent_notifications",
)
SUMS = {
    "projects": "price", "payments": "amount", "expenses": "amount", "equipment": "price",
}
# Kunlik xabarlar hisobi endi navbatda: ko'chirilgan kuni ular takror yuborilmasin
DAILY = ("brief:", "weekly:", "monthly:", "alerts:", "checklist:")


def read(path: Path) -> dict[str, tuple[list[str], list[tuple]]]:
    """Jadval -> (ustunlar, qatorlar). Eski bot to'xtatilgan bo'lishi kerak.
    Nusxadan o'qiladi: SQLite'ning WAL rejimi o'qish uchun ham papkaga yozishni talab qiladi.
    -wal faylida hali asosiy faylga o'tmagan oxirgi yozuvlar bo'lishi mumkin."""
    with tempfile.TemporaryDirectory() as folder:
        for suffix in ("", "-wal"):
            if (part := path.with_name(path.name + suffix)).exists():
                shutil.copyfile(part, Path(folder) / f"eski.db{suffix}")
        with closing(sqlite3.connect(Path(folder) / "eski.db")) as copy:
            try:
                version = copy.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
            except sqlite3.DatabaseError:
                raise ValueError("bu fayl botning eski bazasi emas") from None
            if version != 1:
                raise ValueError(f"noma'lum versiya: {version}")
            data = {}
            for table in TABLES:
                cursor = copy.execute(f"SELECT * FROM {table}")
                data[table] = ([c[0] for c in cursor.description], cursor.fetchall())
            return data


def _sums(rows: list[tuple], user: int, value: int) -> dict[int, int]:
    result: dict[int, int] = {}
    for row in rows:
        result[row[user]] = result.get(row[user], 0) + (row[value] or 0)
    return result


def load(url: str, data: dict[str, tuple[list[str], list[tuple]]]) -> list[str]:
    """Bitta tranzaksiyada yozadi va solishtiradi. Hisobot qatorlarini qaytaradi."""
    report = []
    with psycopg.connect(url) as conn:
        conn.execute("LOCK TABLE users")
        if conn.execute("SELECT EXISTS (SELECT 1 FROM users)").fetchone()[0]:
            raise ValueError("PostgreSQL bazasi bo'sh emas, ma'lumot aralashib ketmasligi uchun to'xtatildi")
        for table, (columns, rows) in data.items():
            names = sql.SQL(", ").join(map(sql.Identifier, columns))
            target = sql.Identifier(table)
            with conn.cursor() as cursor:
                cursor.executemany(
                    sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
                        target, names, sql.SQL(", ").join([sql.Placeholder()] * len(columns))),
                    rows,
                )
            saved = conn.execute(sql.SQL("SELECT {} FROM {}").format(names, target)).fetchall()
            if len(saved) != len(rows):
                raise ValueError(f"{table}: {len(rows)} ta o'rniga {len(saved)} ta yozuv")
            if set(saved) != set(rows):
                raise ValueError(f"{table}: yozuvlar mos kelmadi")
            line = f"{table}: {len(saved)} ta"
            if column := SUMS.get(table):
                user, value = columns.index("user_id"), columns.index(column)
                old, new = _sums(rows, user, value), _sums(saved, user, value)
                if old != new:
                    raise ValueError(f"{table}: summalar mos kelmadi")
                line += f", summa {sum(new.values())}"
            report.append(line)
            if "id" in columns and table != "users":
                # Keyingi yangi yozuv ko'chirilgan ID'lardan keyin boshlansin
                conn.execute(
                    sql.SQL("SELECT setval(pg_get_serial_sequence(%s, 'id'), GREATEST((SELECT MAX(id) FROM {}), 1), "
                            "EXISTS (SELECT 1 FROM {}))").format(target, target), (table,))
        for prefix in DAILY:
            conn.execute(
                """INSERT INTO jobs (user_id, kind, idempotency_key, status, run_at, created_at, finished_at)
                   SELECT user_id, %s, key, 'done', sent_at::timestamptz, sent_at::timestamptz, sent_at::timestamptz
                     FROM sent_notifications WHERE starts_with(key, %s)""",
                (prefix[:-1], prefix),
            )
    return report


def main(args: list[str]) -> None:
    if len(args) != 1:
        sys.exit("Ishlatish: python -m scripts.import_sqlite FAYL")
    path, config = Path(args[0]), load_config()
    if not path.exists():
        sys.exit(f"Fayl topilmadi: {path}")
    try:
        data = read(path)
        migrate(config.database_url, config.backup_dir, datetime.now())
        print("\n".join(load(config.database_url, data)))
    except (ValueError, sqlite3.Error, psycopg.Error) as error:
        sys.exit(f"Ko'chirilmadi, hech narsa yozilmadi: {error}")
    print("Ko'chirildi. Yozuvlar soni, summalar va har bir maydon eski baza bilan bir xil.")


if __name__ == "__main__":
    main(sys.argv[1:])
