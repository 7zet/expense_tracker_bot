from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.domain.enums import DraftStatus, Source, TransactionKind
from app.models._types import created_at_column, str_enum


class RawInput(Base):
    """What the user actually sent (text / transcript / extracted text) — for audit and evals."""

    __tablename__ = "raw_inputs"
    __mapper_args__ = {"eager_defaults": True}  # noqa: RUF012 - load server defaults (RETURNING)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    source: Mapped[Source] = mapped_column(str_enum(Source, "source"))
    text: Mapped[str | None] = mapped_column(Text)
    stt_model: Mapped[str | None] = mapped_column(String(128))
    stt_avg_logprob: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = created_at_column()


class Draft(Base):
    """A parsed, not yet confirmed transaction. `payload` is validated by `DraftPayload`."""

    __tablename__ = "drafts"
    __mapper_args__ = {"eager_defaults": True}  # noqa: RUF012 - load server defaults (RETURNING)
    __table_args__ = (
        Index("ix_drafts_status_expires_at", "status", "expires_at"),
        Index("ix_drafts_user_id_dedup_hash", "user_id", "dedup_hash"),
        Index("ix_drafts_user_id_batch_id", "user_id", "batch_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    source: Mapped[Source] = mapped_column(str_enum(Source, "source"))
    raw_input_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("raw_inputs.id", ondelete="SET NULL")
    )
    chat_id: Mapped[int | None] = mapped_column(BigInteger)
    message_id: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[DraftStatus] = mapped_column(
        str_enum(DraftStatus, "draft_status"),
        default=DraftStatus.PENDING,
        server_default=DraftStatus.PENDING.value,
    )
    transaction_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("transactions.id", ondelete="SET NULL")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Forwarded notifications: sha256(user id + normalized sanitized text) — duplicate guard.
    dedup_hash: Mapped[str | None] = mapped_column(String(64))
    # Forwarded in a burst: drafts shown together on one summary card ("Save all").
    batch_id: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime] = created_at_column()


class Transaction(Base):
    __tablename__ = "transactions"
    __mapper_args__ = {"eager_defaults": True}  # noqa: RUF012 - load server defaults (RETURNING)
    __table_args__ = (
        CheckConstraint("amount_minor > 0", name="amount_positive"),
        Index("ix_transactions_space_id_occurred_at", "space_id", "occurred_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    space_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("spaces.id", ondelete="CASCADE"))
    # NULL: the author deleted their account (/delete_me); shared records stay, anonymized.
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    kind: Mapped[TransactionKind] = mapped_column(str_enum(TransactionKind, "transaction_kind"))
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    # FX snapshot in the space's base currency. NULL = "rate pending" (filled by the FX backfill).
    base_amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    fx_rate: Mapped[Decimal | None] = mapped_column(Numeric(20, 10))
    fx_date: Mapped[date | None] = mapped_column(Date)
    fx_source: Mapped[str | None] = mapped_column(String(32))
    # True when both rate sources were down and the last known rate was used (re-checked later).
    fx_stale: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    category_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("categories.id", ondelete="SET NULL"), index=True
    )
    merchant: Mapped[str | None] = mapped_column(String(128))
    merchant_normalized: Mapped[str | None] = mapped_column(String(64))
    note: Mapped[str | None] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source: Mapped[Source] = mapped_column(str_enum(Source, "source"))
    ai_confidence: Mapped[float | None] = mapped_column(Float)
    raw_input_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("raw_inputs.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None

    def __repr__(self) -> str:
        return f"Transaction(id={self.id}, {self.kind} {self.amount_minor} {self.currency})"


class SpaceHint(Base):
    """How often this user put a merchant into a space (and the category last used there)."""

    __tablename__ = "space_hints"
    __mapper_args__ = {"eager_defaults": True}  # noqa: RUF012 - load server defaults (RETURNING)

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    merchant_normalized: Mapped[str] = mapped_column(String(64), primary_key=True)
    space_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("spaces.id", ondelete="CASCADE"), primary_key=True
    )
    category_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("categories.id", ondelete="SET NULL")
    )
    hits: Mapped[int] = mapped_column(Integer, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
