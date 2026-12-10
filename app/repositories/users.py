from __future__ import annotations

from sqlalchemy import select, update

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

    async def reset_active_space_to_personal(self, space_id: int) -> None:
        """Every user whose active space is `space_id` falls back to their personal space."""
        personal = (
            select(Space.id)
            .where(Space.owner_id == User.id, Space.type == SpaceType.PERSONAL)
            .scalar_subquery()
        )
        await self.session.execute(
            update(User)
            .where(User.active_space_id == space_id)
            .values(active_space_id=personal)
            .execution_options(synchronize_session=False)
        )
