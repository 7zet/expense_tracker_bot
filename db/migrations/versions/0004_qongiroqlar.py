"""Eslatma uchun qo'ng'iroq: foydalanuvchi sozlamasi, vazifa soati va qo'ng'iroq akkaunti holati"""

from alembic import op

revision = "0004"
down_revision = "0003"

SCHEMA = """
-- Qo'ng'iroq faqat o'zi yoqqan odamga qilinadi
ALTER TABLE users ADD COLUMN calls_enabled INTEGER NOT NULL DEFAULT 0 CHECK (calls_enabled IN (0, 1));

ALTER TABLE tasks ADD COLUMN due_time TEXT;

-- Jarayonlar bir-biriga aytadigan holat. 'caller': qo'ng'iroq qiladigan akkaunt va oxirgi faol vaqti
CREATE TABLE app_state (
    key        TEXT PRIMARY KEY,
    value      JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
"""


def upgrade() -> None:
    op.get_bind().exec_driver_sql(SCHEMA)


def downgrade() -> None:
    raise NotImplementedError("Orqaga qaytish zaxira nusxa orqali: python -m scripts.backup restore FAYL")
