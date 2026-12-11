"""drafts.dedup_hash and drafts.batch_id (forwarded bank notifications)

Revision ID: 7c1d9e4f2a6b
Revises: 4b7e2c9d1a3f
Create Date: 2026-12-11 20:00:00.000000+00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "7c1d9e4f2a6b"
down_revision: str | None = "4b7e2c9d1a3f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("drafts", sa.Column("dedup_hash", sa.String(length=64), nullable=True))
    op.add_column("drafts", sa.Column("batch_id", sa.String(length=16), nullable=True))
    op.create_index("ix_drafts_user_id_dedup_hash", "drafts", ["user_id", "dedup_hash"])
    op.create_index("ix_drafts_user_id_batch_id", "drafts", ["user_id", "batch_id"])


def downgrade() -> None:
    op.drop_index("ix_drafts_user_id_batch_id", table_name="drafts")
    op.drop_index("ix_drafts_user_id_dedup_hash", table_name="drafts")
    op.drop_column("drafts", "batch_id")
    op.drop_column("drafts", "dedup_hash")
