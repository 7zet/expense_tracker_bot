"""Maxsus so'rovlar. Loyihadagi qolgan barcha SQL shu yerda."""

from datetime import datetime

from psycopg.types.json import Jsonb

from db.crud import fetch_all, fetch_one
from db.database import Connection

# --- foydalanuvchilar ---


async def get_user(conn: Connection, user_id: int) -> dict | None:
    return await fetch_one(conn, "SELECT * FROM users WHERE id = %s", (user_id,))


async def create_user(conn: Connection, user_id: int, name: str | None, tz: str, now: str) -> None:
    await conn.execute(
        "INSERT INTO users (id, name, tz, created_at) VALUES (%s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
        (user_id, name, tz, now),
    )


async def update_user(conn: Connection, user_id: int, values: dict) -> None:
    if not set(values) <= {"name", "tz", "brief_time", "brief_enabled", "language", "modules_off", "calls_enabled"}:
        raise ValueError("Noto'g'ri ustun")
    await conn.execute(
        f"UPDATE users SET {', '.join(f'{c} = %s' for c in values)} WHERE id = %s",
        (*values.values(), user_id),
    )


async def all_users(conn: Connection) -> list[dict]:
    return await fetch_all(conn, "SELECT * FROM users ORDER BY id")


# --- loyihalar ---

PROJECT_SELECT = """
SELECT p.*, c.name AS client_name, c.phone AS client_phone,
       (SELECT COALESCE(SUM(amount), 0)::bigint FROM payments
         WHERE user_id = p.user_id AND project_id = p.id) AS paid,
       (SELECT COALESCE(SUM(amount), 0)::bigint FROM expenses
         WHERE user_id = p.user_id AND project_id = p.id) AS spent,
       CASE WHEN p.status = 'topshirildi' THEN
         (SELECT changed_on FROM project_status_history
           WHERE user_id = p.user_id AND project_id = p.id AND to_status = 'topshirildi'
           ORDER BY id DESC LIMIT 1) END AS delivered_on
  FROM projects p
  JOIN clients c ON c.user_id = p.user_id AND c.id = p.client_id
 WHERE p.user_id = %s
"""


async def get_project(conn: Connection, user_id: int, project_id: int) -> dict | None:
    return await fetch_one(conn, PROJECT_SELECT + " AND p.id = %s", (user_id, project_id))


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
        ("p.client_id = %s", client_id),
        ("p.status = %s", status),
        ("p.type = %s", type),
        ("p.shoot_date >= %s", shoot_from),
        ("p.shoot_date <= %s", shoot_to),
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
             (SELECT COUNT(*) FROM payments WHERE user_id = %(u)s AND project_id = %(p)s) AS payments,
             (SELECT COUNT(*) FROM file_records WHERE user_id = %(u)s AND project_id = %(p)s) AS files,
             (SELECT COUNT(*) FROM expenses WHERE user_id = %(u)s AND project_id = %(p)s) AS expenses,
             (SELECT COUNT(*) FROM tasks WHERE user_id = %(u)s AND project_id = %(p)s) AS tasks""",
        {"u": user_id, "p": project_id},
    )


async def delete_project_children(conn: Connection, user_id: int, project_id: int) -> None:
    """To'lov, fayl va tarix o'chadi; harajat va vazifalar loyihadan uziladi, lekin qoladi."""
    for table in ("payments", "file_records", "project_status_history"):
        await conn.execute(
            f"DELETE FROM {table} WHERE user_id = %s AND project_id = %s", (user_id, project_id)
        )
    for table in ("expenses", "tasks"):
        await conn.execute(
            f"UPDATE {table} SET project_id = NULL WHERE user_id = %s AND project_id = %s",
            (user_id, project_id),
        )


async def project_rows(conn: Connection, table: str, user_id: int, project_id: int) -> list[dict]:
    if table not in {"payments", "expenses", "file_records", "project_status_history"}:
        raise ValueError(table)
    return await fetch_all(
        conn,
        f"SELECT * FROM {table} WHERE user_id = %s AND project_id = %s ORDER BY id",
        (user_id, project_id),
    )


async def list_files(conn: Connection, user_id: int) -> list[dict]:
    return await fetch_all(
        conn,
        """SELECT f.*, p.title AS project_title, p.status AS project_status, c.name AS client_name
             FROM file_records f
             JOIN projects p ON p.user_id = f.user_id AND p.id = f.project_id
             JOIN clients c ON c.user_id = p.user_id AND c.id = p.client_id
            WHERE f.user_id = %s ORDER BY f.id""",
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
             WHERE m.user_id = %s ORDER BY m.{day}, m.id""",
        (user_id,),
    )


MONEY_ROWS = """
SELECT m.*, p.title AS project_title, c.id AS client_id, c.name AS client_name FROM (
    SELECT 'payment' AS kind, id, amount, paid_on AS day, NULL AS category, method, notes AS note,
           project_id, created_at, updated_at FROM payments WHERE user_id = %(user)s
    UNION ALL
    SELECT 'expense', id, amount, spent_on, category, NULL, description,
           project_id, created_at, updated_at FROM expenses WHERE user_id = %(user)s
) AS m
LEFT JOIN projects p ON p.user_id = %(user)s AND p.id = m.project_id
LEFT JOIN clients c ON c.user_id = %(user)s AND c.id = p.client_id
"""


async def money_page(
    conn: Connection, user_id: int, filters: dict, after: tuple | None, limit: int
) -> tuple[list[dict], dict]:
    """Kirim va chiqim bitta ro'yxatda, yangisi birinchi; filtr bo'yicha jami summalar bilan.
    after: oldingi sahifaning oxirgi qatori (day, created_at, kind, id)."""
    conditions = {
        "kind": "m.kind = %(kind)s",
        "start": "m.day >= %(start)s",
        "end": "m.day <= %(end)s",
        "category": "m.category = %(category)s",
        "project_id": "m.project_id = %(project_id)s",
        "client_id": "c.id = %(client_id)s",
    }
    used = {k: v for k, v in filters.items() if v is not None}
    where = [conditions[k] for k in used]
    params = {**used, "user": user_id, "limit": limit}
    base = MONEY_ROWS + (f" WHERE {' AND '.join(where)}" if where else "")
    sums = await fetch_one(
        conn,
        f"""SELECT COALESCE(SUM(amount) FILTER (WHERE kind = 'payment'), 0)::bigint AS income,
                   COALESCE(SUM(amount) FILTER (WHERE kind = 'expense'), 0)::bigint AS expense,
                   COUNT(*) AS count FROM ({base}) AS t""",
        params,
    )
    if after:
        where.append("(m.day, m.created_at, m.kind, m.id) < (%(a0)s, %(a1)s, %(a2)s, %(a3)s)")
        params.update({f"a{i}": v for i, v in enumerate(after)})
    rows = await fetch_all(
        conn,
        MONEY_ROWS + (f" WHERE {' AND '.join(where)}" if where else "")
        + " ORDER BY m.day DESC, m.created_at DESC, m.kind DESC, m.id DESC LIMIT %(limit)s",
        params,
    )
    return rows, sums


# --- hisobotlar ---


async def totals(conn: Connection, user_id: int, start: str, end: str) -> dict:
    return await fetch_one(
        conn,
        """SELECT
             (SELECT COALESCE(SUM(amount), 0)::bigint FROM payments
               WHERE user_id = %(u)s AND paid_on BETWEEN %(s)s AND %(e)s) AS income,
             (SELECT COALESCE(SUM(amount), 0)::bigint FROM expenses
               WHERE user_id = %(u)s AND spent_on BETWEEN %(s)s AND %(e)s) AS expense""",
        {"u": user_id, "s": start, "e": end},
    )


async def expenses_by_category(conn: Connection, user_id: int, start: str, end: str) -> list[dict]:
    return await fetch_all(
        conn,
        """SELECT category, SUM(amount)::bigint AS amount, COUNT(*) AS count FROM expenses
            WHERE user_id = %s AND spent_on BETWEEN %s AND %s
            GROUP BY category ORDER BY amount DESC, category""",
        (user_id, start, end),
    )


async def by_project_type(conn: Connection, user_id: int, start: str, end: str) -> list[dict]:
    return await fetch_all(
        conn,
        """SELECT type, SUM(income)::bigint AS income, SUM(expense)::bigint AS expense,
                  (SUM(income) - SUM(expense))::bigint AS profit, COUNT(DISTINCT project_id) AS projects
             FROM (
               SELECT p.type, p.id AS project_id, m.amount AS income, 0 AS expense
                 FROM payments m JOIN projects p ON p.user_id = m.user_id AND p.id = m.project_id
                WHERE m.user_id = %(u)s AND m.paid_on BETWEEN %(s)s AND %(e)s
               UNION ALL
               SELECT p.type, p.id, 0, x.amount
                 FROM expenses x JOIN projects p ON p.user_id = x.user_id AND p.id = x.project_id
                WHERE x.user_id = %(u)s AND x.spent_on BETWEEN %(s)s AND %(e)s
             ) AS t GROUP BY type ORDER BY income DESC, type""",
        {"u": user_id, "s": start, "e": end},
    )


async def by_project(conn: Connection, user_id: int, start: str, end: str) -> list[dict]:
    return await fetch_all(
        conn,
        """SELECT p.id AS project_id, p.title, SUM(t.income)::bigint AS income, SUM(t.expense)::bigint AS expense,
                  (SUM(t.income) - SUM(t.expense))::bigint AS profit
             FROM (
               SELECT project_id, amount AS income, 0 AS expense FROM payments
                WHERE user_id = %(u)s AND paid_on BETWEEN %(s)s AND %(e)s
               UNION ALL
               SELECT project_id, 0, amount FROM expenses
                WHERE user_id = %(u)s AND spent_on BETWEEN %(s)s AND %(e)s AND project_id IS NOT NULL
             ) AS t JOIN projects p ON p.user_id = %(u)s AND p.id = t.project_id
            GROUP BY p.id, p.title ORDER BY profit DESC, p.id""",
        {"u": user_id, "s": start, "e": end},
    )


async def top_clients(
    conn: Connection, user_id: int, start: str, end: str, limit: int
) -> list[dict]:
    return await fetch_all(
        conn,
        """SELECT c.id AS client_id, c.name, SUM(m.amount)::bigint AS amount
             FROM payments m
             JOIN projects p ON p.user_id = m.user_id AND p.id = m.project_id
             JOIN clients c ON c.user_id = p.user_id AND c.id = p.client_id
            WHERE m.user_id = %s AND m.paid_on BETWEEN %s AND %s
            GROUP BY c.id, c.name ORDER BY amount DESC, c.id LIMIT %s""",
        (user_id, start, end, limit),
    )


async def cash_flow(
    conn: Connection, user_id: int, start: str, end: str, *, monthly: bool
) -> list[dict]:
    length = 7 if monthly else 10
    return await fetch_all(
        conn,
        """SELECT period, SUM(income)::bigint AS income, SUM(expense)::bigint AS expense FROM (
               SELECT SUBSTR(paid_on, 1, %(n)s) AS period, amount AS income, 0 AS expense
                 FROM payments WHERE user_id = %(u)s AND paid_on BETWEEN %(s)s AND %(e)s
               UNION ALL
               SELECT SUBSTR(spent_on, 1, %(n)s), 0, amount
                 FROM expenses WHERE user_id = %(u)s AND spent_on BETWEEN %(s)s AND %(e)s
           ) AS t GROUP BY period ORDER BY period""",
        {"u": user_id, "s": start, "e": end, "n": length},
    )


# --- shablon, eslatma, suhbat, tasdiq ---


async def get_template(conn: Connection, user_id: int, name_key: str) -> dict | None:
    return await fetch_one(
        conn, "SELECT * FROM templates WHERE user_id = %s AND name_key = %s", (user_id, name_key)
    )


async def pending_reminders(conn: Connection, user_id: int) -> list[dict]:
    return await fetch_all(
        conn,
        "SELECT * FROM reminders WHERE user_id = %s AND sent_at IS NULL ORDER BY remind_at, id",
        (user_id,),
    )


async def due_reminders(conn: Connection, user_id: int, now: str) -> list[dict]:
    return await fetch_all(
        conn,
        """SELECT * FROM reminders WHERE user_id = %s AND sent_at IS NULL AND remind_at <= %s
            ORDER BY remind_at, id""",
        (user_id, now),
    )


async def get_notification(conn: Connection, user_id: int, key: str) -> str | None:
    row = await fetch_one(
        conn, "SELECT sent_at FROM sent_notifications WHERE user_id = %s AND key = %s", (user_id, key)
    )
    return row["sent_at"] if row else None


async def save_notification(conn: Connection, user_id: int, key: str, now: str) -> None:
    await conn.execute(
        """INSERT INTO sent_notifications (user_id, key, sent_at) VALUES (%s, %s, %s)
           ON CONFLICT (user_id, key) DO UPDATE SET sent_at = excluded.sent_at""",
        (user_id, key, now),
    )


async def last_messages(conn: Connection, user_id: int, limit: int) -> list[dict]:
    rows = await fetch_all(
        conn,
        "SELECT * FROM messages WHERE user_id = %s ORDER BY id DESC LIMIT %s",
        (user_id, limit),
    )
    return rows[::-1]


async def clear_messages(conn: Connection, user_id: int) -> None:
    await conn.execute("DELETE FROM messages WHERE user_id = %s", (user_id,))


async def trim_messages(conn: Connection, user_id: int, keep: int) -> None:
    await conn.execute(
        """DELETE FROM messages WHERE user_id = %s AND id NOT IN
             (SELECT id FROM messages WHERE user_id = %s ORDER BY id DESC LIMIT %s)""",
        (user_id, user_id, keep),
    )


async def add_pending(conn: Connection, user_id: int, values: dict) -> None:
    data = {**values, "user_id": user_id, "payload": Jsonb(values.get("payload") or {})}
    await conn.execute(
        """INSERT INTO pending_actions
                  (token, user_id, action, kind, record_id, description, payload, created_at, expires_at)
           VALUES (%(token)s, %(user_id)s, %(action)s, %(kind)s, %(record_id)s, %(description)s, %(payload)s,
                   %(created_at)s, %(expires_at)s)""",
        data,
    )


async def get_pending(conn: Connection, user_id: int, action: str, token: str, now: str) -> dict | None:
    return await fetch_one(
        conn,
        "SELECT * FROM pending_actions WHERE user_id = %s AND action = %s AND token = %s AND expires_at > %s",
        (user_id, action, token, now),
    )


async def list_pending(conn: Connection, user_id: int, action: str, now: str) -> list[dict]:
    return await fetch_all(
        conn,
        """SELECT * FROM pending_actions WHERE user_id = %s AND action = %s AND expires_at > %s
            ORDER BY created_at, id""",
        (user_id, action, now),
    )


async def replace_pending(conn: Connection, user_id: int, pending_id: int, values: dict) -> None:
    """Token ham almashadi: eski xabardagi tugma yangi mazmunni tasdiqlab yubormasin."""
    await conn.execute(
        """UPDATE pending_actions SET token = %(token)s, description = %(description)s,
                  payload = %(payload)s, created_at = %(created_at)s, expires_at = %(expires_at)s
            WHERE user_id = %(user_id)s AND id = %(id)s""",
        {**values, "payload": Jsonb(values["payload"]), "user_id": user_id, "id": pending_id},
    )


async def drop_pending(conn: Connection, user_id: int, action: str, token: str) -> bool:
    cursor = await conn.execute(
        "DELETE FROM pending_actions WHERE user_id = %s AND action = %s AND token = %s", (user_id, action, token)
    )
    return cursor.rowcount > 0


async def drop_expired_pending(conn: Connection, now: str) -> None:
    await conn.execute("DELETE FROM pending_actions WHERE expires_at <= %s", (now,))


# --- amallar jurnali va takroriy so'rovlar ---


async def add_audit(
    conn: Connection, user_id: int, source: str, action: str, kind: str, record_id: int | None,
    data: dict, now: str,
) -> None:
    await conn.execute(
        """INSERT INTO audit_log (user_id, source, action, kind, record_id, data, created_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s)""",
        (user_id, source, action, kind, record_id, Jsonb(data), now),
    )


async def list_audit(conn: Connection, user_id: int, limit: int) -> list[dict]:
    return await fetch_all(
        conn, "SELECT * FROM audit_log WHERE user_id = %s ORDER BY id DESC LIMIT %s", (user_id, limit)
    )


async def get_saved_response(conn: Connection, user_id: int, key: str) -> dict | None:
    return await fetch_one(
        conn, "SELECT request, response FROM idempotency_keys WHERE user_id = %s AND key = %s", (user_id, key)
    )


async def save_response(
    conn: Connection, user_id: int, key: str, request: str, response: dict, now: str, keep_after: str
) -> None:
    await conn.execute("DELETE FROM idempotency_keys WHERE user_id = %s AND created_at < %s", (user_id, keep_after))
    await conn.execute(
        "INSERT INTO idempotency_keys (user_id, key, request, response, created_at) VALUES (%s, %s, %s, %s, %s)",
        (user_id, key, request, Jsonb(response), now),
    )


# --- navbat ---


async def enqueue(conn: Connection, job: dict) -> bool:
    """False: shu kalitli ish oldin qo'yilgan."""
    cursor = await conn.execute(
        """INSERT INTO jobs (user_id, kind, idempotency_key, payload, run_at, expires_at, created_at)
           VALUES (%(user_id)s, %(kind)s, %(key)s, %(payload)s, %(run_at)s, %(expires_at)s, %(now)s)
           ON CONFLICT (user_id, idempotency_key) DO NOTHING""",
        {**job, "payload": Jsonb(job["payload"])},
    )
    return cursor.rowcount > 0


async def claim_job(conn: Connection, now: datetime, locked_until: datetime, calls: bool) -> dict | None:
    """Navbatdagi ishni band qiladi. SKIP LOCKED: ikkita worker bitta ishni ola olmaydi.
    Muddati o'tgan qulf: uni olgan worker ish o'rtasida to'xtab qolgan.
    calls: qo'ng'iroqlarni faqat calls/ jarayoni oladi, qolgan hamma ishni scheduler."""
    return await fetch_one(
        conn,
        """UPDATE jobs SET status = 'running', attempts = attempts + 1, locked_until = %(until)s
            WHERE id = (SELECT id FROM jobs
                         WHERE (status = 'pending' AND run_at <= %(now)s
                                OR status = 'running' AND locked_until <= %(now)s)
                           AND (expires_at IS NULL OR expires_at > %(now)s)
                           AND (kind = 'call') = %(calls)s
                         ORDER BY run_at, id LIMIT 1 FOR UPDATE SKIP LOCKED)
        RETURNING *""",
        {"now": now, "until": locked_until, "calls": calls},
    )


async def finish_job(
    conn: Connection, job_id: int, status: str, now: datetime, error: str | None
) -> None:
    await conn.execute(
        """UPDATE jobs SET status = %s, finished_at = %s, last_error = COALESCE(%s, last_error),
                  locked_until = NULL WHERE id = %s""",
        (status, now, error, job_id),
    )


async def retry_job(conn: Connection, job_id: int, run_at: datetime, error: str) -> None:
    await conn.execute(
        "UPDATE jobs SET status = 'pending', run_at = %s, last_error = %s, locked_until = NULL WHERE id = %s",
        (run_at, error, job_id),
    )


async def clean_jobs(conn: Connection, now: datetime, keep_after: datetime) -> None:
    await conn.execute(
        """UPDATE jobs SET status = 'expired', finished_at = %(now)s, locked_until = NULL
            WHERE expires_at <= %(now)s
              AND (status = 'pending' OR status = 'running' AND locked_until <= %(now)s)""",
        {"now": now},
    )
    await conn.execute("DELETE FROM jobs WHERE finished_at < %s", (keep_after,))


async def waiting_calls(conn: Connection, user_id: int) -> list[dict]:
    return await fetch_all(
        conn, "SELECT * FROM jobs WHERE user_id = %s AND kind = 'call' AND status = 'pending' FOR UPDATE", (user_id,)
    )


async def set_job_payload(conn: Connection, job_id: int, payload: dict) -> None:
    await conn.execute("UPDATE jobs SET payload = %s WHERE id = %s", (Jsonb(payload), job_id))


# --- jarayonlar holati ---


async def save_state(conn: Connection, key: str, value: dict, now: datetime) -> None:
    await conn.execute(
        """INSERT INTO app_state (key, value, updated_at) VALUES (%s, %s, %s)
           ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at""",
        (key, Jsonb(value), now),
    )


async def get_state(conn: Connection, key: str) -> dict | None:
    return await fetch_one(conn, "SELECT * FROM app_state WHERE key = %s", (key,))
