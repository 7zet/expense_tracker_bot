"""Maxsus so'rovlar. Loyihadagi qolgan barcha SQL shu yerda."""

from aiosqlite import Connection

from db.crud import fetch_all, fetch_one

# --- foydalanuvchilar ---


async def get_user(conn: Connection, user_id: int) -> dict | None:
    return await fetch_one(conn, "SELECT * FROM users WHERE id = ?", (user_id,))


async def create_user(conn: Connection, user_id: int, name: str | None, tz: str, now: str) -> None:
    await conn.execute(
        "INSERT OR IGNORE INTO users (id, name, tz, created_at) VALUES (?, ?, ?, ?)",
        (user_id, name, tz, now),
    )


async def update_user(conn: Connection, user_id: int, values: dict) -> None:
    if not set(values) <= {"name", "tz", "brief_time", "brief_enabled"}:
        raise ValueError("Noto'g'ri ustun")
    await conn.execute(
        f"UPDATE users SET {', '.join(f'{c} = ?' for c in values)} WHERE id = ?",
        (*values.values(), user_id),
    )


async def all_users(conn: Connection) -> list[dict]:
    return await fetch_all(conn, "SELECT * FROM users ORDER BY id")


# --- loyihalar ---

PROJECT_SELECT = """
SELECT p.*, c.name AS client_name, c.phone AS client_phone,
       (SELECT COALESCE(SUM(amount), 0) FROM payments
         WHERE user_id = p.user_id AND project_id = p.id) AS paid,
       (SELECT COALESCE(SUM(amount), 0) FROM expenses
         WHERE user_id = p.user_id AND project_id = p.id) AS spent,
       CASE WHEN p.status = 'topshirildi' THEN
         (SELECT changed_on FROM project_status_history
           WHERE user_id = p.user_id AND project_id = p.id AND to_status = 'topshirildi'
           ORDER BY id DESC LIMIT 1) END AS delivered_on
  FROM projects p
  JOIN clients c ON c.user_id = p.user_id AND c.id = p.client_id
 WHERE p.user_id = ?
"""


async def get_project(conn: Connection, user_id: int, project_id: int) -> dict | None:
    return await fetch_one(conn, PROJECT_SELECT + " AND p.id = ?", (user_id, project_id))


async def list_projects(
    conn: Connection,
    user_id: int,
    *,
    client_id: int | None = None,
    status: str | None = None,
    type: str | None = None,
    shoot_from: str | None = None,
    shoot_to: str | None = None,
) -> list[dict]:
    sql, params = PROJECT_SELECT, [user_id]
    for clause, value in (
        ("p.client_id = ?", client_id),
        ("p.status = ?", status),
        ("p.type = ?", type),
        ("p.shoot_date >= ?", shoot_from),
        ("p.shoot_date <= ?", shoot_to),
    ):
        if value is not None:
            sql += f" AND {clause}"
            params.append(value)
    sql += " ORDER BY p.shoot_date IS NULL, p.shoot_date, p.shoot_time IS NULL, p.shoot_time, p.id"
    return await fetch_all(conn, sql, params)


async def project_children(conn: Connection, user_id: int, project_id: int) -> dict:
    return await fetch_one(
        conn,
        """SELECT
             (SELECT COUNT(*) FROM payments WHERE user_id = :u AND project_id = :p) AS payments,
             (SELECT COUNT(*) FROM file_records WHERE user_id = :u AND project_id = :p) AS files,
             (SELECT COUNT(*) FROM expenses WHERE user_id = :u AND project_id = :p) AS expenses,
             (SELECT COUNT(*) FROM tasks WHERE user_id = :u AND project_id = :p) AS tasks""",
        {"u": user_id, "p": project_id},
    )


async def delete_project_children(conn: Connection, user_id: int, project_id: int) -> None:
    """To'lov, fayl va tarix o'chadi; harajat va vazifalar loyihadan uziladi, lekin qoladi."""
    for table in ("payments", "file_records", "project_status_history"):
        await conn.execute(
            f"DELETE FROM {table} WHERE user_id = ? AND project_id = ?", (user_id, project_id)
        )
    for table in ("expenses", "tasks"):
        await conn.execute(
            f"UPDATE {table} SET project_id = NULL WHERE user_id = ? AND project_id = ?",
            (user_id, project_id),
        )


async def project_rows(conn: Connection, table: str, user_id: int, project_id: int) -> list[dict]:
    if table not in {"payments", "expenses", "file_records", "project_status_history"}:
        raise ValueError(table)
    return await fetch_all(
        conn,
        f"SELECT * FROM {table} WHERE user_id = ? AND project_id = ? ORDER BY id",
        (user_id, project_id),
    )


async def list_files(conn: Connection, user_id: int) -> list[dict]:
    return await fetch_all(
        conn,
        """SELECT f.*, p.title AS project_title, p.status AS project_status, c.name AS client_name
             FROM file_records f
             JOIN projects p ON p.user_id = f.user_id AND p.id = f.project_id
             JOIN clients c ON c.user_id = p.user_id AND c.id = p.client_id
            WHERE f.user_id = ? ORDER BY f.id""",
        (user_id,),
    )


async def list_money(conn: Connection, table: str, user_id: int) -> list[dict]:
    """To'lov yoki harajatlar sana tartibida, loyiha va mijoz nomi bilan."""
    if table not in {"payments", "expenses"}:
        raise ValueError(table)
    day = "paid_on" if table == "payments" else "spent_on"
    return await fetch_all(
        conn,
        f"""SELECT m.*, p.title AS project_title, c.name AS client_name
              FROM {table} m
              LEFT JOIN projects p ON p.user_id = m.user_id AND p.id = m.project_id
              LEFT JOIN clients c ON c.user_id = p.user_id AND c.id = p.client_id
             WHERE m.user_id = ? ORDER BY m.{day}, m.id""",
        (user_id,),
    )


# --- hisobotlar ---


async def totals(conn: Connection, user_id: int, start: str, end: str) -> dict:
    return await fetch_one(
        conn,
        """SELECT
             (SELECT COALESCE(SUM(amount), 0) FROM payments
               WHERE user_id = :u AND paid_on BETWEEN :s AND :e) AS income,
             (SELECT COALESCE(SUM(amount), 0) FROM expenses
               WHERE user_id = :u AND spent_on BETWEEN :s AND :e) AS expense""",
        {"u": user_id, "s": start, "e": end},
    )


async def expenses_by_category(conn: Connection, user_id: int, start: str, end: str) -> list[dict]:
    return await fetch_all(
        conn,
        """SELECT category, SUM(amount) AS amount, COUNT(*) AS count FROM expenses
            WHERE user_id = ? AND spent_on BETWEEN ? AND ?
            GROUP BY category ORDER BY amount DESC, category""",
        (user_id, start, end),
    )


async def by_project_type(conn: Connection, user_id: int, start: str, end: str) -> list[dict]:
    return await fetch_all(
        conn,
        """SELECT type, SUM(income) AS income, SUM(expense) AS expense,
                  SUM(income) - SUM(expense) AS profit, COUNT(DISTINCT project_id) AS projects
             FROM (
               SELECT p.type, p.id AS project_id, m.amount AS income, 0 AS expense
                 FROM payments m JOIN projects p ON p.user_id = m.user_id AND p.id = m.project_id
                WHERE m.user_id = :u AND m.paid_on BETWEEN :s AND :e
               UNION ALL
               SELECT p.type, p.id, 0, x.amount
                 FROM expenses x JOIN projects p ON p.user_id = x.user_id AND p.id = x.project_id
                WHERE x.user_id = :u AND x.spent_on BETWEEN :s AND :e
             ) AS t GROUP BY type ORDER BY income DESC, type""",
        {"u": user_id, "s": start, "e": end},
    )


async def top_clients(
    conn: Connection, user_id: int, start: str, end: str, limit: int
) -> list[dict]:
    return await fetch_all(
        conn,
        """SELECT c.id AS client_id, c.name, SUM(m.amount) AS amount
             FROM payments m
             JOIN projects p ON p.user_id = m.user_id AND p.id = m.project_id
             JOIN clients c ON c.user_id = p.user_id AND c.id = p.client_id
            WHERE m.user_id = ? AND m.paid_on BETWEEN ? AND ?
            GROUP BY c.id, c.name ORDER BY amount DESC, c.id LIMIT ?""",
        (user_id, start, end, limit),
    )


async def cash_flow(
    conn: Connection, user_id: int, start: str, end: str, *, monthly: bool
) -> list[dict]:
    length = 7 if monthly else 10
    return await fetch_all(
        conn,
        """SELECT period, SUM(income) AS income, SUM(expense) AS expense FROM (
               SELECT SUBSTR(paid_on, 1, :n) AS period, amount AS income, 0 AS expense
                 FROM payments WHERE user_id = :u AND paid_on BETWEEN :s AND :e
               UNION ALL
               SELECT SUBSTR(spent_on, 1, :n), 0, amount
                 FROM expenses WHERE user_id = :u AND spent_on BETWEEN :s AND :e
           ) AS t GROUP BY period ORDER BY period""",
        {"u": user_id, "s": start, "e": end, "n": length},
    )


# --- shablon, eslatma, suhbat, tasdiq ---


async def get_template(conn: Connection, user_id: int, name_key: str) -> dict | None:
    return await fetch_one(
        conn, "SELECT * FROM templates WHERE user_id = ? AND name_key = ?", (user_id, name_key)
    )


async def pending_reminders(conn: Connection, user_id: int) -> list[dict]:
    return await fetch_all(
        conn,
        "SELECT * FROM reminders WHERE user_id = ? AND sent_at IS NULL ORDER BY remind_at, id",
        (user_id,),
    )


async def due_reminders(conn: Connection, user_id: int, now: str) -> list[dict]:
    return await fetch_all(
        conn,
        """SELECT * FROM reminders WHERE user_id = ? AND sent_at IS NULL AND remind_at <= ?
            ORDER BY remind_at, id""",
        (user_id, now),
    )


async def get_notification(conn: Connection, user_id: int, key: str) -> str | None:
    row = await fetch_one(
        conn, "SELECT sent_at FROM sent_notifications WHERE user_id = ? AND key = ?", (user_id, key)
    )
    return row["sent_at"] if row else None


async def save_notification(conn: Connection, user_id: int, key: str, now: str) -> None:
    await conn.execute(
        """INSERT INTO sent_notifications (user_id, key, sent_at) VALUES (?, ?, ?)
           ON CONFLICT (user_id, key) DO UPDATE SET sent_at = excluded.sent_at""",
        (user_id, key, now),
    )


async def last_messages(conn: Connection, user_id: int, limit: int) -> list[dict]:
    rows = await fetch_all(
        conn,
        "SELECT * FROM messages WHERE user_id = ? ORDER BY id DESC LIMIT ?",
        (user_id, limit),
    )
    return rows[::-1]


async def clear_messages(conn: Connection, user_id: int) -> None:
    await conn.execute("DELETE FROM messages WHERE user_id = ?", (user_id,))


async def trim_messages(conn: Connection, user_id: int, keep: int) -> None:
    await conn.execute(
        """DELETE FROM messages WHERE user_id = ? AND id NOT IN
             (SELECT id FROM messages WHERE user_id = ? ORDER BY id DESC LIMIT ?)""",
        (user_id, user_id, keep),
    )


async def get_pending(conn: Connection, user_id: int, token: str, now: str) -> dict | None:
    return await fetch_one(
        conn,
        "SELECT * FROM pending_actions WHERE user_id = ? AND token = ? AND expires_at > ?",
        (user_id, token, now),
    )


async def list_pending(conn: Connection, user_id: int, now: str) -> list[dict]:
    return await fetch_all(
        conn,
        """SELECT * FROM pending_actions WHERE user_id = ? AND expires_at > ?
            ORDER BY created_at""",
        (user_id, now),
    )


async def drop_pending(conn: Connection, user_id: int, token: str) -> bool:
    cursor = await conn.execute(
        "DELETE FROM pending_actions WHERE user_id = ? AND token = ?", (user_id, token)
    )
    return cursor.rowcount > 0


async def drop_expired_pending(conn: Connection, now: str) -> None:
    await conn.execute("DELETE FROM pending_actions WHERE expires_at <= ?", (now,))
