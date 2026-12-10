from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select

from app.domain.enums import Role, SpaceType
from app.models import Membership, Space
from app.repositories.base import Repository


class SpaceRepository(Repository):
    async def get(self, space_id: int) -> Space | None:
        return await self.session.get(Space, space_id)

    async def add(self, space: Space) -> Space:
        self.session.add(space)
        await self.session.flush()
        return space

    async def get_personal(self, owner_id: int) -> Space | None:
        result = await self.session.scalars(
            select(Space).where(Space.owner_id == owner_id, Space.type == SpaceType.PERSONAL)
        )
        return result.first()

    async def list_for_user(
        self, user_id: int, *, include_archived: bool = False
    ) -> Sequence[tuple[Space, Role]]:
        """Spaces the user is a member of, personal first, then by creation order."""
        stmt = (
            select(Space, Membership.role)
            .join(Membership, Membership.space_id == Space.id)
            .where(Membership.user_id == user_id)
            .order_by((Space.type != SpaceType.PERSONAL), Space.created_at, Space.id)
        )
        if not include_archived:
            stmt = stmt.where(Space.archived_at.is_(None))
        result = await self.session.execute(stmt)
        return [(space, role) for space, role in result.tuples()]


class MembershipRepository(Repository):
    async def get(self, space_id: int, user_id: int) -> Membership | None:
        return await self.session.get(Membership, (space_id, user_id))

    async def add(self, membership: Membership) -> Membership:
        self.session.add(membership)
        await self.session.flush()
        return membership
