"""Category use-cases."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.categories import DEFAULT_CATEGORIES
from app.domain.enums import TransactionKind
from app.models import Category
from app.repositories import CategoryRepository


class CategoryService:
    def __init__(self, session: AsyncSession) -> None:
        self.categories = CategoryRepository(session)

    async def seed_defaults(self, space_id: int) -> list[Category]:
        """Create the default category set (CLAUDE.md §7) in a new space."""
        return await self.categories.add_many(
            Category(
                space_id=space_id,
                name_uz=item.name_uz,
                name_en=item.name_en,
                emoji=item.emoji,
                kind=item.kind,
                is_default=True,
            )
            for item in DEFAULT_CATEGORIES
        )

    async def list_for_space(
        self, space_id: int, *, kind: TransactionKind | None = None
    ) -> Sequence[Category]:
        return await self.categories.list_for_space(space_id, kind=kind)
