from __future__ import annotations

from sqlalchemy import delete, select, update

from app.domain.enums import SpaceType
from app.models import Space, User
from app.repositories.base import Repository


class UserRepository(Repository):
    async def get(self, user_id: int) -> User | None:
        return await self.session.get(User, user_id)

    async def get_by_tg_id(self, tg_id: int) -> User | None:
        result = await self.session.scalars(select(User).where(User.tg_id == tg_id))
        return result.first()

    async def add(self, user: User) -> User:
        self.session.add(user)
        await self.session.flush()
        return user

    async def delete(self, user: User) -> None:
        """Hard delete; memberships, drafts, raw inputs, hints, rules and invites cascade, and
        `transactions.created_by` becomes NULL."""
        await self.session.execute(
            delete(User).where(User.id == user.id).execution_options(synchronize_session=False)
        )
        self.session.expunge(user)

    async def reset_active_space_to_personal(
        self, space_id: int, *, user_id: int | None = None
    ) -> None:
        """Every user (or only `user_id`) whose active space is `space_id` falls back to their
        personal space."""
        personal = (
            select(Space.id)
            .where(Space.owner_id == User.id, Space.type == SpaceType.PERSONAL)
            .scalar_subquery()
        )
        stmt = update(User).where(User.active_space_id == space_id)
        if user_id is not None:
            stmt = stmt.where(User.id == user_id)
        await self.session.execute(
            stmt.values(active_space_id=personal).execution_options(synchronize_session=False)
        )

    async def list_by_ids(self, user_ids: list[int]) -> list[User]:
        if not user_ids:
            return []
        return list((await self.session.scalars(select(User).where(User.id.in_(user_ids)))).all())
