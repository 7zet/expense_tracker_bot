from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    false,
    text,
)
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
    # Per-member switch for "X added a record" notifications in shared spaces.
    notifications_muted: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    joined_at: Mapped[datetime] = created_at_column()


class Invite(Base):
    """An invite link `https://t.me/<bot>?start=inv_<token>` into a shared space."""

    __tablename__ = "invites"
    __mapper_args__ = {"eager_defaults": True}  # noqa: RUF012 - load server defaults (RETURNING)
    __table_args__ = (
        CheckConstraint("max_uses > 0", name="max_uses_positive"),
        CheckConstraint("uses >= 0 AND uses <= max_uses", name="uses_in_range"),
        CheckConstraint("role <> 'owner'", name="not_owner"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    space_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("spaces.id", ondelete="CASCADE"), index=True
    )
    token: Mapped[str] = mapped_column(String(64), unique=True)
    role: Mapped[Role] = mapped_column(str_enum(Role, "role"))
    created_by: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    max_uses: Mapped[int] = mapped_column(Integer)
    uses: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at_column()

    def __repr__(self) -> str:
        return f"Invite(id={self.id}, space_id={self.space_id}, role={self.role})"
