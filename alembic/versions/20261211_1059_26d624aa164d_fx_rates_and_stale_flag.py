"""fx rates (CBU + fallback) and transactions.fx_stale

Revision ID: 26d624aa164d
Revises: 63ee666c560d
Create Date: 2026-12-11 10:59:21.480946+00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "26d624aa164d"
down_revision: str | None = "63ee666c560d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "fx_rates",
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("rate_to_uzs", sa.Numeric(precision=24, scale=10), nullable=False),
        sa.Column(
            "fetched_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("date", "currency", "source", name=op.f("pk_fx_rates")),
    )
    op.create_index("ix_fx_rates_currency_date", "fx_rates", ["currency", "date"], unique=False)
    op.add_column(
        "transactions", sa.Column("fx_stale", sa.Boolean(), server_default="false", nullable=False)
    )


def downgrade() -> None:
    op.drop_column("transactions", "fx_stale")
    op.drop_index("ix_fx_rates_currency_date", table_name="fx_rates")
    op.drop_table("fx_rates")
