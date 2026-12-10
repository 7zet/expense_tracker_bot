from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.domain.enums import Role, SpaceType
from app.models._types import created_at_column, str_enum


class Space(Base):
    __tablename__ = "spaces"
    __table_args__ = (
        # At most one personal space per user.
        Index(
            "uq_spaces_owner_personal",
            "owner_id",
            unique=True,
            postgresql_where=text("type = 'personal'"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    type: Mapped[SpaceType] = mapped_column(str_enum(SpaceType, "space_type"))
    base_currency: Mapped[str] = mapped_column(String(3), server_default="UZS")
    description: Mapped[str | None] = mapped_column(Text)
    owner_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at_column()

    @property
    def is_archived(self) -> bool:
        return self.archived_at is not None

    def __repr__(self) -> str:
        return f"Space(id={self.id}, type={self.type}, name={self.name!r})"


class Membership(Base):
    __tablename__ = "memberships"

    space_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("spaces.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    role: Mapped[Role] = mapped_column(str_enum(Role, "role"))
    joined_at: Mapped[datetime] = created_at_column()
