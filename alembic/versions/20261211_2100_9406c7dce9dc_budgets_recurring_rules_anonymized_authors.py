"""budgets, budget_alerts, recurring_rules; transactions.created_by nullable (SET NULL)

Revision ID: 9406c7dce9dc
Revises: 7c1d9e4f2a6b
Create Date: 2026-12-11 17:53:24.577981+00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "9406c7dce9dc"
down_revision: str | None = "7c1d9e4f2a6b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "budgets",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("space_id", sa.BigInteger(), nullable=False),
        sa.Column("category_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "period",
            sa.Enum(
                "monthly",
                name="budget_period",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            server_default="monthly",
            nullable=False,
        ),
        sa.Column("limit_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("limit_minor > 0", name=op.f("ck_budgets_limit_positive")),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["categories.id"],
            name=op.f("fk_budgets_category_id_categories"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["space_id"], ["spaces.id"], name=op.f("fk_budgets_space_id_spaces"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_budgets")),
    )
    op.create_index(
        "uq_budgets_space_category",
        "budgets",
        ["space_id", "category_id"],
        unique=True,
        postgresql_where=sa.text("category_id IS NOT NULL"),
    )
    op.create_index(
        "uq_budgets_space_total",
        "budgets",
        ["space_id"],
        unique=True,
        postgresql_where=sa.text("category_id IS NULL"),
    )
    op.create_table(
        "budget_alerts",
        sa.Column("budget_id", sa.BigInteger(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("threshold", sa.SmallInteger(), nullable=False),
        sa.Column(
            "sent_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint("threshold > 0", name=op.f("ck_budget_alerts_threshold_positive")),
        sa.ForeignKeyConstraint(
            ["budget_id"],
            ["budgets.id"],
            name=op.f("fk_budget_alerts_budget_id_budgets"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "budget_id", "period_start", "threshold", name=op.f("pk_budget_alerts")
        ),
    )
    op.create_table(
        "recurring_rules",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("space_id", sa.BigInteger(), nullable=False),
        sa.Column("created_by", sa.BigInteger(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "expense",
                "income",
                name="transaction_kind",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("category_id", sa.BigInteger(), nullable=True),
        sa.Column("merchant", sa.String(length=128), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "frequency",
            sa.Enum(
                "monthly",
                "weekly",
                name="recurring_frequency",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("day", sa.SmallInteger(), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "paused_reason",
            sa.Enum(
                "left_space",
                "space_archived",
                "no_permission",
                name="recurring_pause_reason",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=True,
        ),
        sa.Column("source_transaction_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(frequency = 'monthly' AND day BETWEEN 1 AND 31) "
            "OR (frequency = 'weekly' AND day BETWEEN 0 AND 6)",
            name=op.f("ck_recurring_rules_day_in_range"),
        ),
        sa.CheckConstraint("amount_minor > 0", name=op.f("ck_recurring_rules_amount_positive")),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["categories.id"],
            name=op.f("fk_recurring_rules_category_id_categories"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_recurring_rules_created_by_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_transaction_id"],
            ["transactions.id"],
            name=op.f("fk_recurring_rules_source_transaction_id_transactions"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["space_id"],
            ["spaces.id"],
            name=op.f("fk_recurring_rules_space_id_spaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recurring_rules")),
    )
    op.create_index(
        "ix_recurring_rules_active_next_run_at",
        "recurring_rules",
        ["active", "next_run_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_recurring_rules_created_by"), "recurring_rules", ["created_by"], unique=False
    )
    op.create_index(
        op.f("ix_recurring_rules_space_id"), "recurring_rules", ["space_id"], unique=False
    )
    op.alter_column("transactions", "created_by", existing_type=sa.BIGINT(), nullable=True)
    op.drop_constraint(op.f("fk_transactions_created_by_users"), "transactions", type_="foreignkey")
    op.create_foreign_key(
        op.f("fk_transactions_created_by_users"),
        "transactions",
        "users",
        ["created_by"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    # Records of deleted accounts have no author; NOT NULL can't be restored with them in place.
    op.execute("DELETE FROM transactions WHERE created_by IS NULL")
    op.drop_constraint(op.f("fk_transactions_created_by_users"), "transactions", type_="foreignkey")
    op.create_foreign_key(
        op.f("fk_transactions_created_by_users"),
        "transactions",
        "users",
        ["created_by"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.alter_column("transactions", "created_by", existing_type=sa.BIGINT(), nullable=False)
    op.drop_index(op.f("ix_recurring_rules_space_id"), table_name="recurring_rules")
    op.drop_index(op.f("ix_recurring_rules_created_by"), table_name="recurring_rules")
    op.drop_index("ix_recurring_rules_active_next_run_at", table_name="recurring_rules")
    op.drop_table("recurring_rules")
    op.drop_table("budget_alerts")
    op.drop_index(
        "uq_budgets_space_total",
        table_name="budgets",
        postgresql_where=sa.text("category_id IS NULL"),
    )
    op.drop_index(
        "uq_budgets_space_category",
        table_name="budgets",
        postgresql_where=sa.text("category_id IS NOT NULL"),
    )
    op.drop_table("budgets")
