"""Barcha jadvallar uchun umumiy amallar. Har bir so'rov user_id bilan cheklangan.

Jadval va ustun nomlari faqat koddan keladi (services/fields.py), hech qachon
foydalanuvchi yoki modeldan emas.
"""

from typing import Any

from aiosqlite import Connection

USER_TABLES = frozenset(
    {
        "clients", "projects", "project_status_history", "payments", "expenses", "equipment",
        "file_records", "templates", "tasks", "reminders", "messages", "pending_actions",
    }
)


def _check(table: str, columns: Any = ()) -> None:
    if table not in USER_TABLES or not all(c.isidentifier() for c in columns):
        raise ValueError(f"Noto'g'ri jadval yoki ustun: {table}")


async def fetch_all(conn: Connection, sql: str, params: Any = ()) -> list[dict]:
    cursor = await conn.execute(sql, params)
    return [dict(row) for row in await cursor.fetchall()]


async def fetch_one(conn: Connection, sql: str, params: Any = ()) -> dict | None:
    cursor = await conn.execute(sql, params)
    row = await cursor.fetchone()
    return dict(row) if row else None


async def insert(conn: Connection, table: str, user_id: int, values: dict) -> int:
    _check(table, values)
    data = {**values, "user_id": user_id}
    cursor = await conn.execute(
        f"INSERT INTO {table} ({', '.join(data)}) VALUES ({', '.join('?' * len(data))})",
        tuple(data.values()),
    )
    return cursor.lastrowid


async def get(conn: Connection, table: str, user_id: int, record_id: int) -> dict | None:
    _check(table)
    return await fetch_one(
        conn, f"SELECT * FROM {table} WHERE user_id = ? AND id = ?", (user_id, record_id)
    )


async def list_rows(conn: Connection, table: str, user_id: int) -> list[dict]:
    _check(table)
    return await fetch_all(conn, f"SELECT * FROM {table} WHERE user_id = ? ORDER BY id", (user_id,))


async def update(
    conn: Connection, table: str, user_id: int, record_id: int, values: dict
) -> bool:
    _check(table, values)
    cursor = await conn.execute(
        f"UPDATE {table} SET {', '.join(f'{c} = ?' for c in values)} WHERE user_id = ? AND id = ?",
        (*values.values(), user_id, record_id),
    )
    return cursor.rowcount > 0


async def delete(conn: Connection, table: str, user_id: int, record_id: int) -> bool:
    _check(table)
    cursor = await conn.execute(
        f"DELETE FROM {table} WHERE user_id = ? AND id = ?", (user_id, record_id)
    )
    return cursor.rowcount > 0


async def recent(conn: Connection, table: str, user_id: int, limit: int) -> list[dict]:
    _check(table)
    return await fetch_all(
        conn,
        f"SELECT * FROM {table} WHERE user_id = ? ORDER BY created_at DESC, id DESC LIMIT ?",
        (user_id, limit),
    )
