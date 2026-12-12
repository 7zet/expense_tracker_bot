"""${message}"""

from alembic import op

revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}


def upgrade() -> None:
    op.get_bind().exec_driver_sql("""
    """)


def downgrade() -> None:
    raise NotImplementedError("Orqaga qaytish zaxira nusxa orqali: python -m scripts.backup restore FAYL")
