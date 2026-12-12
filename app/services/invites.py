"""Invite links into shared spaces: create, list, revoke, accept."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import Role
from app.domain.invites import (
    DEFAULT_EXPIRY,
    DEFAULT_MAX_USES,
    MAX_USES_LIMIT,
    generate_token,
)
from app.domain.permissions import Action, PermissionDeniedError, can_grant_role, ensure_allowed
from app.models import Invite, Space, User
from app.repositories import InviteRepository, MembershipRepository, SpaceRepository
from app.services.drafts import Clock, utcnow
from app.services.errors import (
    AlreadyMemberError,
    InvalidInputError,
    InviteExpiredError,
    InviteNotFoundError,
    InviteRevokedError,
    InviteUsedUpError,
    NotFoundError,
)
from app.services.spaces import SpaceService

MIN_EXPIRY: Final = timedelta(hours=1)
MAX_EXPIRY: Final = timedelta(days=90)


@dataclass(frozen=True, slots=True)
class JoinResult:
    space: Space
    role: Role
    notify: list[User]  # owner and admins to tell about the new member


class _AlreadyMember(Exception):  # noqa: N818 - internal control flow inside a savepoint
    pass


class InviteService:
    def __init__(self, session: AsyncSession, *, clock: Clock = utcnow) -> None:
        self.session = session
        self.invites = InviteRepository(session)
        self.memberships = MembershipRepository(session)
        self.spaces_repo = SpaceRepository(session)
        self.spaces = SpaceService(session)
        self.clock = clock

    async def _managed_space(self, user: User, space_id: int, action: Action) -> tuple[Space, Role]:
        space, role = await self.spaces.get_for_member(user, space_id)
        ensure_allowed(role, action, space.type)
        self.spaces.unarchived_or_raise(space)
        return space, role

    async def create(
        self,
        user: User,
        space_id: int,
        *,
        role: Role = Role.MEMBER,
        expires_in: timedelta = DEFAULT_EXPIRY,
        max_uses: int = DEFAULT_MAX_USES,
    ) -> Invite:
        """Owner/admin of a shared space; the invite's role may not exceed the creator's."""
        space, actor_role = await self._managed_space(user, space_id, Action.INVITE_MEMBERS)
        if not can_grant_role(actor_role, role):
            raise PermissionDeniedError(actor_role, Action.INVITE_MEMBERS, space.type)
        if not 1 <= max_uses <= MAX_USES_LIMIT or not MIN_EXPIRY <= expires_in <= MAX_EXPIRY:
            raise InvalidInputError("invite limits")
        return await self.invites.add(
            Invite(
                space_id=space.id,
                token=generate_token(),
                role=role,
                created_by=user.id,
                expires_at=self.clock() + expires_in,
                max_uses=max_uses,
                uses=0,
            )
        )

    async def list_active(self, user: User, space_id: int) -> tuple[Space, list[Invite]]:
        space, _role = await self._managed_space(user, space_id, Action.MANAGE_INVITES)
        return space, list(await self.invites.list_active(space.id, self.clock()))

    async def get(self, user: User, invite_id: int) -> Invite:
        invite = await self.invites.get(invite_id)
        if invite is None:
            raise NotFoundError(f"invite {invite_id} not found")
        await self._managed_space(user, invite.space_id, Action.MANAGE_INVITES)
        return invite

    async def revoke(self, user: User, invite_id: int) -> Invite:
        invite = await self.get(user, invite_id)
        if invite.revoked_at is None:
            invite.revoked_at = self.clock()
            await self.session.flush()
        return invite

    def _check_usable(self, invite: Invite) -> None:
        if invite.revoked_at is not None:
            raise InviteRevokedError(f"invite {invite.id} revoked")
        if invite.expires_at <= self.clock():
            raise InviteExpiredError(f"invite {invite.id} expired")
        if invite.uses >= invite.max_uses:
            raise InviteUsedUpError(f"invite {invite.id} used up")

    async def accept(self, user: User, token: str) -> JoinResult:
        """Join the invite's space with the invite's role; the space becomes the active one.

        Checks: unknown token / archived space → not found; already a member (checked first,
        so an old link still says "you're already in"); revoked; expired; used up. The use is
        taken with a conditional UPDATE and the membership inserted ON CONFLICT DO NOTHING,
        both inside one savepoint, so concurrent joins never overshoot `max_uses` and a
        double tap never costs two uses.
        """
        invite = await self.invites.get_by_token(token)
        space = await self.spaces_repo.get(invite.space_id) if invite else None
        if invite is None or space is None or space.is_archived:
            raise InviteNotFoundError("unknown invite")
        if await self.memberships.get(space.id, user.id) is not None:
            raise AlreadyMemberError(space.id, space.name)
        self._check_usable(invite)
        # The link is only as good as its creator's rights *today*: someone who was removed or
        # demoted must not let people (or themselves) back in.
        creator = await self.memberships.get(space.id, invite.created_by)
        if not can_grant_role(creator.role if creator else None, invite.role):
            raise InviteRevokedError(f"invite {invite.id}: its creator may no longer invite")

        try:
            async with self.session.begin_nested():
                if not await self.invites.consume(invite.id, self.clock()):
                    await self.session.refresh(invite)
                    self._check_usable(invite)
                    raise InviteUsedUpError(f"invite {invite.id} used up")  # pragma: no cover
                if not await self.memberships.insert_if_absent(space.id, user.id, invite.role):
                    raise _AlreadyMember
        except _AlreadyMember:
            raise AlreadyMemberError(space.id, space.name) from None
        await self.session.refresh(invite)

        user.active_space_id = space.id
        await self.session.flush()
        return JoinResult(
            space=space,
            role=invite.role,
            notify=await self.spaces.managers(space.id, exclude_user_id=user.id),
        )
