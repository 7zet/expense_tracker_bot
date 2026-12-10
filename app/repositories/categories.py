from __future__ import annotations

from collections.abc import Iterable, Sequence

from sqlalchemy import select

from app.domain.enums import TransactionKind
from app.models import Category
from app.repositories.base import Repository


class CategoryRepository(Repository):
    async def add_many(self, categories: Iterable[Category]) -> list[Category]:
        items = list(categories)
        self.session.add_all(items)
        await self.session.flush()
        return items

    async def list_for_space(
        self,
        space_id: int,
        *,
        kind: TransactionKind | None = None,
        include_archived: bool = False,
    ) -> Sequence[Category]:
        stmt = select(Category).where(Category.space_id == space_id).order_by(Category.id)
        if kind is not None:
            stmt = stmt.where(Category.kind == kind)
        if not include_archived:
            stmt = stmt.where(Category.archived_at.is_(None))
        return (await self.session.scalars(stmt)).all()
