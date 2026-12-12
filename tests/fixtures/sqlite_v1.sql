-- Sana: 'YYYY-MM-DD' va vaqt: 'HH:MM' foydalanuvchi zonasida; *_at ustunlari UTC ISO.
-- (user_id, ...) kompozit kalitlar boshqa foydalanuvchi yozuviga bog'lanishni baza darajasida to'sadi.

CREATE TABLE users (
    id            INTEGER PRIMARY KEY,          -- Telegram ID
    name          TEXT,
    tz            TEXT NOT NULL,
    brief_time    TEXT NOT NULL DEFAULT '08:00',
    brief_enabled INTEGER NOT NULL DEFAULT 1 CHECK (brief_enabled IN (0, 1)),
    created_at    TEXT NOT NULL
);

CREATE TABLE clients (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    name       TEXT NOT NULL,
    phone      TEXT,
    notes      TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (user_id, id)
);

CREATE TABLE projects (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    client_id  INTEGER NOT NULL,
    title      TEXT NOT NULL,
    type       TEXT NOT NULL,
    status     TEXT NOT NULL,
    shoot_date TEXT,
    shoot_time TEXT,
    location   TEXT,
    price      INTEGER CHECK (price IS NULL OR (typeof(price) = 'integer' AND price >= 0)),
    deadline   TEXT,
    notes      TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (user_id, id),
    FOREIGN KEY (user_id, client_id) REFERENCES clients(user_id, id)
);
CREATE INDEX idx_projects_client ON projects(user_id, client_id);
CREATE INDEX idx_projects_shoot ON projects(user_id, shoot_date);

CREATE TABLE project_status_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    project_id  INTEGER NOT NULL,
    from_status TEXT,
    to_status   TEXT NOT NULL,
    changed_on  TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    FOREIGN KEY (user_id, project_id) REFERENCES projects(user_id, id)
);
CREATE INDEX idx_history_project ON project_status_history(user_id, project_id);

CREATE TABLE payments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    project_id INTEGER NOT NULL,
    amount     INTEGER NOT NULL CHECK (typeof(amount) = 'integer' AND amount > 0),
    paid_on    TEXT NOT NULL,
    method     TEXT,
    notes      TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id, project_id) REFERENCES projects(user_id, id)
);
CREATE INDEX idx_payments_project ON payments(user_id, project_id);
CREATE INDEX idx_payments_date ON payments(user_id, paid_on);

CREATE TABLE expenses (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id),
    project_id  INTEGER,
    amount      INTEGER NOT NULL CHECK (typeof(amount) = 'integer' AND amount > 0),
    category    TEXT NOT NULL,
    description TEXT,
    spent_on    TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    FOREIGN KEY (user_id, project_id) REFERENCES projects(user_id, id)
);
CREATE INDEX idx_expenses_project ON expenses(user_id, project_id);
CREATE INDEX idx_expenses_date ON expenses(user_id, spent_on);

CREATE TABLE equipment (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id),
    name        TEXT NOT NULL,
    category    TEXT NOT NULL,
    serial      TEXT,
    price       INTEGER CHECK (price IS NULL OR (typeof(price) = 'integer' AND price > 0)),
    status      TEXT NOT NULL,
    holder      TEXT,
    return_date TEXT,
    notes       TEXT,
    created_at  TEXT NOT NULL
);
CREATE INDEX idx_equipment_user ON equipment(user_id);

CREATE TABLE file_records (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL REFERENCES users(id),
    project_id   INTEGER NOT NULL,
    disk         TEXT NOT NULL,
    path         TEXT,
    size_gb      REAL CHECK (size_gb IS NULL OR size_gb > 0),
    has_backup   INTEGER NOT NULL DEFAULT 0 CHECK (has_backup IN (0, 1)),
    delete_after TEXT,
    created_at   TEXT NOT NULL,
    FOREIGN KEY (user_id, project_id) REFERENCES projects(user_id, id)
);
CREATE INDEX idx_files_project ON file_records(user_id, project_id);

CREATE TABLE templates (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    name       TEXT NOT NULL,
    name_key   TEXT NOT NULL,
    body       TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (user_id, name_key)
);

CREATE TABLE tasks (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    project_id INTEGER,
    title      TEXT NOT NULL,
    due_date   TEXT,
    done_at    TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id, project_id) REFERENCES projects(user_id, id)
);
CREATE INDEX idx_tasks_user ON tasks(user_id, done_at, due_date);

CREATE TABLE reminders (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    text       TEXT NOT NULL,
    remind_at  TEXT NOT NULL,
    sent_at    TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_reminders_due ON reminders(sent_at, remind_at);

CREATE TABLE messages (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL REFERENCES users(id),
    user_text      TEXT NOT NULL,
    assistant_text TEXT NOT NULL,
    created_at     TEXT NOT NULL
);
CREATE INDEX idx_messages_user ON messages(user_id, id);

CREATE TABLE pending_actions (
    token       TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id),
    kind        TEXT NOT NULL,
    record_id   INTEGER NOT NULL,
    description TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL
);

CREATE TABLE sent_notifications (
    user_id INTEGER NOT NULL REFERENCES users(id),
    key     TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    PRIMARY KEY (user_id, key)
);
