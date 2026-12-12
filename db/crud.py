"""Barcha jadvallar uchun umumiy amallar. Har bir so'rov user_id bilan cheklangan.

Jadval va ustun nomlari faqat koddan keladi (services/fields.py), hech qachon
foydalanuvchi yoki modeldan emas.
"""

from typing import Any

from db.database import Connection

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
    return await cursor.fetchall()


async def fetch_one(conn: Connection, sql: str, params: Any = ()) -> dict | None:
    cursor = await conn.execute(sql, params)
    return await cursor.fetchone()


def _clean(values: dict) -> tuple:
    """Postgres matnda NUL belgisini qabul qilmaydi."""
    return tuple(v.replace("\x00", "") if isinstance(v, str) else v for v in values.values())


async def insert(conn: Connection, table: str, user_id: int, values: dict) -> int | None:
    _check(table, values)
    data = {**values, "user_id": user_id}
    row = await fetch_one(
        conn,
        f"INSERT INTO {table} ({', '.join(data)}) VALUES ({', '.join(['%s'] * len(data))}) RETURNING *",
        _clean(data),
    )
    return row.get("id")  # pending_actions kaliti token


async def get(conn: Connection, table: str, user_id: int, record_id: int) -> dict | None:
    _check(table)
    return await fetch_one(
        conn, f"SELECT * FROM {table} WHERE user_id = %s AND id = %s", (user_id, record_id)
    )


async def list_rows(conn: Connection, table: str, user_id: int) -> list[dict]:
    _check(table)
    return await fetch_all(conn, f"SELECT * FROM {table} WHERE user_id = %s ORDER BY id", (user_id,))


async def update(
    conn: Connection, table: str, user_id: int, record_id: int, values: dict
) -> bool:
    _check(table, values)
    cursor = await conn.execute(
        f"UPDATE {table} SET {', '.join(f'{c} = %s' for c in values)} WHERE user_id = %s AND id = %s",
        (*_clean(values), user_id, record_id),
    )
    return cursor.rowcount > 0


async def delete(conn: Connection, table: str, user_id: int, record_id: int) -> bool:
    _check(table)
    cursor = await conn.execute(
        f"DELETE FROM {table} WHERE user_id = %s AND id = %s", (user_id, record_id)
    )
    return cursor.rowcount > 0


async def recent(conn: Connection, table: str, user_id: int, limit: int) -> list[dict]:
    _check(table)
    return await fetch_all(
        conn,
        f"SELECT * FROM {table} WHERE user_id = %s ORDER BY created_at DESC, id DESC LIMIT %s",
        (user_id, limit),
    )
