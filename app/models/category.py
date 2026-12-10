from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, String, false
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.domain.enums import Language, TransactionKind
from app.models._types import str_enum


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    space_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("spaces.id", ondelete="CASCADE"), index=True
    )
    name_uz: Mapped[str] = mapped_column(String(64))
    name_en: Mapped[str] = mapped_column(String(64))
    emoji: Mapped[str] = mapped_column(String(16))
    kind: Mapped[TransactionKind] = mapped_column(str_enum(TransactionKind, "transaction_kind"))
    is_default: Mapped[bool] = mapped_column(Boolean, server_default=false())
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    def name(self, language: Language) -> str:
        return self.name_uz if language is Language.UZ else self.name_en

    def __repr__(self) -> str:
        return f"Category(id={self.id}, {self.emoji} {self.name_en!r})"
