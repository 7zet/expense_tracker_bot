"""Account deletion, `/delete_me` (CLAUDE.md §2.8).

Deleted: the personal space and every owned space nobody else is in (with all their records,
categories, budgets and rules), memberships, drafts, raw inputs, space hints, recurring rules,
invite links created by the user, and the user row itself.

Kept: live records the user added to spaces that belong to other people. They are part of the
group's totals, so they stay without an author (`transactions.created_by` → NULL); records the
user had already deleted there are purged. Budgets belong to a space, not to a person.

Refused while the user owns a shared space with other members: ownership has to be transferred,
or the space deleted, first.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import SpaceType
from app.logging import get_logger
from app.models import Space, User
from app.repositories import (
    DraftRepository,
    MembershipRepository,
    SpaceRepository,
    TransactionRepository,
    UserRepository,
)
from app.services.errors import ServiceError

log = get_logger(__name__)


class AccountDeletionBlockedError(ServiceError):
    """The user still owns shared spaces with other members."""

    def __init__(self, spaces: list[Space]) -> None:
        self.spaces = spaces
        super().__init__(f"owns {len(spaces)} shared space(s) with other members")


@dataclass(frozen=True, slots=True)
class DeletionPlan:
    blocking: list[Space]  # owned, with other members: transfer or delete first
    deleted: list[Space]  # owned, nobody else in them (the personal space included)
    left: list[Space]  # other people's spaces the user is a member of
    kept_records: int  # records that stay there without an author

    @property
    def is_blocked(self) -> bool:
        return bool(self.blocking)


class AccountService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.users = UserRepository(session)
        self.spaces = SpaceRepository(session)
        self.memberships = MembershipRepository(session)
        self.transactions = TransactionRepository(session)
        self.drafts = DraftRepository(session)

    async def plan(self, user: User, *, lock: bool = False) -> DeletionPlan:
        """What deletion would do right now. `lock=True` also blocks concurrent joins."""
        blocking: list[Space] = []
        deleted: list[Space] = []
        owned = await self.spaces.list_owned(user.id, lock=lock)
        for space in owned:
            shared = (
                space.type is not SpaceType.PERSONAL and await self.memberships.count(space.id) > 1
            )
            (blocking if shared else deleted).append(space)
        owned_ids = {space.id for space in owned}
        memberships = await self.spaces.list_for_user(user.id, include_archived=True)
        return DeletionPlan(
            blocking=blocking,
            deleted=deleted,
            left=[space for space, _role in memberships if space.id not in owned_ids],
            kept_records=await self.transactions.count_by_author_outside(
                user.id, sorted(owned_ids)
            ),
        )

    async def delete(self, user: User) -> DeletionPlan:
        """Delete everything (see the module docstring). Raises AccountDeletionBlockedError."""
        plan = await self.plan(user, lock=True)
        if plan.is_blocked:
            raise AccountDeletionBlockedError(plan.blocking)
        user_id = user.id
        for space in plan.deleted:
            # Former members may still have drafts aimed at it.
            await self.drafts.cancel_pending_for_space(space.id)
            await self.users.reset_active_space_to_personal(space.id)
            await self.spaces.delete(space)
        await self.transactions.purge_deleted_by_author(user_id)
        await self.users.delete(user)
        log.info(
            "account.deleted",
            user_id=user_id,
            spaces=len(plan.deleted),
            kept_records=plan.kept_records,
        )
        return plan
