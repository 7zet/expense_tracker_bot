"""Har bir jadvaldagi yozuvlar soni va pul summalari. Ko'chirishdan oldin va keyin solishtirish uchun."""

import psycopg
from psycopg import sql

from config import load_config


def counts(url: str) -> list[str]:
    with psycopg.connect(url) as conn:
        tables = [row[0] for row in conn.execute(
            "SELECT table_name FROM information_schema.tables"
            " WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY table_name"
        )]
        lines = []
        for table in tables:
            row = conn.execute(sql.SQL("SELECT COUNT(*) FROM {}").format(sql.Identifier(table))).fetchone()
            lines.append(f"{table} {row[0]}")
        for table in ("payments", "expenses"):
            row = conn.execute(
                sql.SQL("SELECT COALESCE(SUM(amount), 0)::bigint FROM {}").format(sql.Identifier(table))
            ).fetchone()
            lines.append(f"{table}.amount {row[0]}")
        return lines


if __name__ == "__main__":
    print("\n".join(counts(load_config().database_url)))
