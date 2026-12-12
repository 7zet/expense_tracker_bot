from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.domain.enums import BudgetPeriod
from app.models._types import created_at_column, str_enum


class Budget(Base):
    """Monthly spending limit of a space (`category_id` NULL) or of one category in it.

    The limit is in the space's base currency (`currency` records which one it was set in).
    """

    __tablename__ = "budgets"
    __mapper_args__ = {"eager_defaults": True}  # noqa: RUF012 - load server defaults (RETURNING)
    __table_args__ = (
        CheckConstraint("limit_minor > 0", name="limit_positive"),
        # One space-wide budget per space, and one per category.
        Index(
            "uq_budgets_space_total",
            "space_id",
            unique=True,
            postgresql_where=text("category_id IS NULL"),
        ),
        Index(
            "uq_budgets_space_category",
            "space_id",
            "category_id",
            unique=True,
            postgresql_where=text("category_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    space_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("spaces.id", ondelete="CASCADE"))
    category_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("categories.id", ondelete="CASCADE")
    )
    period: Mapped[BudgetPeriod] = mapped_column(
        str_enum(BudgetPeriod, "budget_period"),
        default=BudgetPeriod.MONTHLY,
        server_default=BudgetPeriod.MONTHLY.value,
    )
    limit_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    def __repr__(self) -> str:
        return f"Budget(id={self.id}, space_id={self.space_id}, category_id={self.category_id})"


class BudgetAlert(Base):
    """ "Warning sent" marker: one row per budget, period and threshold (80 / 100 %).

    The primary key makes the warning idempotent: concurrent saves race on
    `INSERT … ON CONFLICT DO NOTHING RETURNING`, only the winner sends.
    """

    __tablename__ = "budget_alerts"
    __table_args__ = (CheckConstraint("threshold > 0", name="threshold_positive"),)

    budget_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("budgets.id", ondelete="CASCADE"), primary_key=True
    )
    period_start: Mapped[date] = mapped_column(Date, primary_key=True)
    threshold: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    sent_at: Mapped[datetime] = created_at_column()
