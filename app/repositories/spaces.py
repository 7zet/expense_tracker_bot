from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.domain.enums import Role, SpaceType
from app.models import Invite, Membership, Space, User
from app.repositories.base import Repository


class SpaceRepository(Repository):
    async def get(self, space_id: int) -> Space | None:
        return await self.session.get(Space, space_id)

    async def lock(self, space_id: int) -> None:
        """`FOR NO KEY UPDATE`: blocks other member management, not new records (their foreign
        key only needs a key share lock)."""
        await self.session.get(
            Space, space_id, with_for_update={"key_share": True}, populate_existing=True
        )

    async def add(self, space: Space) -> Space:
        self.session.add(space)
        await self.session.flush()
        return space

    async def delete(self, space: Space) -> None:
        """Hard delete; memberships, categories, invites, hints and records cascade in the DB."""
        await self.session.execute(delete(Space).where(Space.id == space.id))
        self.session.expunge(space)

    async def list_owned(self, owner_id: int, *, lock: bool = False) -> Sequence[Space]:
        """Every space the user owns, archived ones included. `lock=True` row-locks them, which
        also makes concurrent joins (FK on memberships) wait."""
        stmt = select(Space).where(Space.owner_id == owner_id).order_by(Space.id)
        if lock:
            stmt = stmt.with_for_update()
        return (await self.session.scalars(stmt)).all()

    async def get_personal(self, owner_id: int) -> Space | None:
        result = await self.session.scalars(
            select(Space).where(Space.owner_id == owner_id, Space.type == SpaceType.PERSONAL)
        )
        return result.first()

    async def list_for_user(
        self, user_id: int, *, include_archived: bool = False, only_archived: bool = False
    ) -> Sequence[tuple[Space, Role]]:
        """Spaces the user is a member of, personal first, then by creation order."""
        stmt = (
            select(Space, Membership.role)
            .join(Membership, Membership.space_id == Space.id)
            .where(Membership.user_id == user_id)
            .order_by((Space.type != SpaceType.PERSONAL), Space.created_at, Space.id)
        )
        if only_archived:
            stmt = stmt.where(Space.archived_at.is_not(None))
        elif not include_archived:
            stmt = stmt.where(Space.archived_at.is_(None))
        result = await self.session.execute(stmt)
        return [(space, role) for space, role in result.tuples()]

    async def claim_finished_trips(self, now: datetime, limit: int = 100) -> list[Space]:
        """Archive trips whose `ends_at` has passed and return them.

        The conditional UPDATE … RETURNING is the idempotency guard: a trip is returned by
        exactly one run, even with two workers racing.
        """
        stmt = (
            update(Space)
            .where(
                Space.id.in_(
                    select(Space.id)
                    .where(
                        Space.type == SpaceType.TRIP,
                        Space.archived_at.is_(None),
                        Space.ends_at.is_not(None),
                        Space.ends_at <= now,
                    )
                    .order_by(Space.ends_at)
                    .limit(limit)
                    .with_for_update(skip_locked=True)
                ),
                Space.archived_at.is_(None),
            )
            .values(archived_at=now)
            .returning(Space)
            .execution_options(synchronize_session=False, populate_existing=True)
        )
        return list((await self.session.scalars(stmt)).all())


class MembershipRepository(Repository):
    async def get(self, space_id: int, user_id: int) -> Membership | None:
        return await self.session.get(Membership, (space_id, user_id))

    async def reload(self, space_id: int) -> None:
        """Replace memberships of the space already loaded in this session by what is
        committed now (including "no longer a member")."""
        for known in list(self.session.sync_session.identity_map.values()):
            if isinstance(known, Membership) and known.space_id == space_id:
                self.session.expire(known)
        await self.session.scalars(
            select(Membership)
            .where(Membership.space_id == space_id)
            .execution_options(populate_existing=True)
        )

    async def add(self, membership: Membership) -> Membership:
        self.session.add(membership)
        await self.session.flush()
        return membership

    async def insert_if_absent(self, space_id: int, user_id: int, role: Role) -> bool:
        """Race-safe join: True if the membership was created, False if it already existed."""
        stmt = (
            insert(Membership)
            .values(space_id=space_id, user_id=user_id, role=role)
            .on_conflict_do_nothing(index_elements=[Membership.space_id, Membership.user_id])
            .returning(Membership.user_id)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none() is not None

    async def remove(self, space_id: int, user_id: int) -> None:
        await self.session.execute(
            delete(Membership).where(Membership.space_id == space_id, Membership.user_id == user_id)
        )
        membership = await self.session.get(Membership, (space_id, user_id))
        if membership is not None:  # drop the stale object from the identity map
            self.session.expunge(membership)

    async def list_members(self, space_id: int) -> list[tuple[Membership, User]]:
        """Members with their users: owner first, then admins, members, viewers; by join time."""
        rank = {Role.OWNER: 0, Role.ADMIN: 1, Role.MEMBER: 2, Role.VIEWER: 3}
        stmt = (
            select(Membership, User)
            .join(User, User.id == Membership.user_id)
            .where(Membership.space_id == space_id)
            .order_by(Membership.joined_at, User.id)
        )
        rows = [(m, u) for m, u in (await self.session.execute(stmt)).tuples()]
        return sorted(rows, key=lambda row: rank[row[0].role])

    async def count(self, space_id: int) -> int:
        stmt = select(func.count()).where(Membership.space_id == space_id)
        return int((await self.session.execute(stmt)).scalar_one())


class InviteRepository(Repository):
    async def add(self, invite: Invite) -> Invite:
        self.session.add(invite)
        await self.session.flush()
        return invite

    async def get(self, invite_id: int) -> Invite | None:
        return await self.session.get(Invite, invite_id)

    async def get_by_token(self, token: str) -> Invite | None:
        return (await self.session.scalars(select(Invite).where(Invite.token == token))).first()

    async def list_active(self, space_id: int, now: datetime) -> Sequence[Invite]:
        stmt = (
            select(Invite)
            .where(
                Invite.space_id == space_id,
                Invite.revoked_at.is_(None),
                Invite.expires_at > now,
                Invite.uses < Invite.max_uses,
            )
            .order_by(Invite.created_at.desc(), Invite.id.desc())
        )
        return (await self.session.scalars(stmt)).all()

    async def revoke_by_creator(self, space_id: int, user_id: int, now: datetime) -> int:
        result = await self.session.execute(
            update(Invite)
            .where(
                Invite.space_id == space_id,
                Invite.created_by == user_id,
                Invite.revoked_at.is_(None),
            )
            .values(revoked_at=now)
            .execution_options(synchronize_session="evaluate")
        )
        return int(result.rowcount or 0)  # type: ignore[attr-defined]

    async def consume(self, invite_id: int, now: datetime) -> bool:
        """Atomically take one use. False when the invite is revoked, expired or used up.

        Concurrent joins serialize on the row lock; under READ COMMITTED the second UPDATE
        re-checks `uses < max_uses` against the committed value, so `uses` never overshoots.
        """
        stmt = (
            update(Invite)
            .where(
                Invite.id == invite_id,
                Invite.revoked_at.is_(None),
                Invite.expires_at > now,
                Invite.uses < Invite.max_uses,
            )
            .values(uses=Invite.uses + 1)
            .returning(Invite.id)
            .execution_options(synchronize_session=False)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none() is not None
