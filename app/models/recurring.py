from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    Text,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.domain.enums import RecurringFrequency, RecurringPauseReason, TransactionKind
from app.models._types import created_at_column, str_enum


class RecurringRule(Base):
    """A template that becomes a *draft* (never a saved record) on every due date.

    `day`: 1..31 for monthly rules (clamped to the month's last day), 0..6 (Monday = 0) for
    weekly ones. `next_run_at` is RUN_HOUR local time (`timezone`) of the next due date.
    """

    __tablename__ = "recurring_rules"
    __mapper_args__ = {"eager_defaults": True}  # noqa: RUF012 - load server defaults (RETURNING)
    __table_args__ = (
        CheckConstraint("amount_minor > 0", name="amount_positive"),
        CheckConstraint(
            "(frequency = 'monthly' AND day BETWEEN 1 AND 31) "
            "OR (frequency = 'weekly' AND day BETWEEN 0 AND 6)",
            name="day_in_range",
        ),
        Index("ix_recurring_rules_active_next_run_at", "active", "next_run_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    space_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("spaces.id", ondelete="CASCADE"), index=True
    )
    created_by: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[TransactionKind] = mapped_column(str_enum(TransactionKind, "transaction_kind"))
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    category_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("categories.id", ondelete="SET NULL")
    )
    merchant: Mapped[str | None] = mapped_column(String(128))
    note: Mapped[str | None] = mapped_column(Text)
    frequency: Mapped[RecurringFrequency] = mapped_column(
        str_enum(RecurringFrequency, "recurring_frequency")
    )
    day: Mapped[int] = mapped_column(SmallInteger)
    timezone: Mapped[str] = mapped_column(String(64))
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    # Set when the system paused the rule; NULL when a person paused it (or it is active).
    paused_reason: Mapped[RecurringPauseReason | None] = mapped_column(
        str_enum(RecurringPauseReason, "recurring_pause_reason")
    )
    source_transaction_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("transactions.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    def __repr__(self) -> str:
        return f"RecurringRule(id={self.id}, {self.frequency} day={self.day})"
