from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.domain.enums import DEFAULT_LANGUAGE, Language
from app.models._types import created_at_column, str_enum


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tg_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    username: Mapped[str | None] = mapped_column(String(64))
    first_name: Mapped[str | None] = mapped_column(String(128))
    language: Mapped[Language] = mapped_column(
        str_enum(Language, "language"),
        default=DEFAULT_LANGUAGE,
        server_default=DEFAULT_LANGUAGE.value,
    )
    timezone: Mapped[str] = mapped_column(String(64), server_default="Asia/Tashkent")
    # users <-> spaces is a cycle (spaces.owner_id); use_alter lets create_all / drop_all order it.
    active_space_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("spaces.id", ondelete="SET NULL", use_alter=True),
    )
    created_at: Mapped[datetime] = created_at_column()

    def __repr__(self) -> str:
        return f"User(id={self.id}, tg_id={self.tg_id})"
