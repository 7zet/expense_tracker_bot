"""Space use-cases. Every state change is permission-checked here (app.domain.permissions)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.domain.enums import RecurringPauseReason, Role, SpaceType
from app.domain.money import normalize_currency
from app.domain.permissions import (
    Action,
    PermissionDeniedError,
    can_grant_role,
    can_manage_member,
    ensure_allowed,
    is_allowed,
)
from app.domain.spaces import normalize_description, normalize_space_name
from app.models import Category, Membership, Space, User
from app.repositories import (
    BudgetRepository,
    DraftRepository,
    InviteRepository,
    MembershipRepository,
    RecurringRuleRepository,
    SpaceRepository,
    TransactionRepository,
    UserRepository,
)
from app.services.categories import CategoryService
from app.services.errors import (
    BaseCurrencyLockedError,
    ConflictError,
    MemberNotManageableError,
    NotFoundError,
    OwnerCannotLeaveError,
    ServiceError,
    SpaceArchivedError,
)

# Space types whose members get "X added a record" notifications.
NOTIFYING_SPACE_TYPES = frozenset({SpaceType.TEAM, SpaceType.TRIP})


@dataclass(frozen=True, slots=True)
class SpaceView:
    """A space as seen by one user."""

    space: Space
    role: Role
    is_active: bool


@dataclass(frozen=True, slots=True)
class MemberView:
    user: User
    role: Role
    muted: bool
    joined_at: datetime


@dataclass(frozen=True, slots=True)
class DeletedSpace:
    """What is left to tell people after a space was deleted."""

    space_id: int
    name: str
    members: list[User]  # former members, the acting owner excluded


class SpaceService:
    def __init__(self, session: AsyncSession, *, default_currency: str | None = None) -> None:
        self.session = session
        self.spaces = SpaceRepository(session)
        self.memberships = MembershipRepository(session)
        self.users = UserRepository(session)
        self.categories = CategoryService(session)
        self.default_currency = default_currency or get_settings().default_currency

    # ------------------------------------------------------------------ create
    async def create(
        self,
        owner: User,
        *,
        name: str,
        space_type: SpaceType,
        base_currency: str | None = None,
        description: str | None = None,
        starts_at: datetime | None = None,
        ends_at: datetime | None = None,
    ) -> Space:
        """Create a space with `owner` as its owner member and the default categories."""
        is_personal = space_type is SpaceType.PERSONAL
        if is_personal and await self.spaces.get_personal(owner.id) is not None:
            raise ConflictError("user already has a personal space")
        if starts_at and ends_at and ends_at < starts_at:
            raise ServiceError("ends_at must not be before starts_at")

        space = await self.spaces.add(
            Space(
                name=normalize_space_name(name),
                type=space_type,
                base_currency=normalize_currency(base_currency or self.default_currency),
                description=description,
                owner_id=owner.id,
                starts_at=starts_at,
                ends_at=ends_at,
            )
        )
        await self.memberships.add(Membership(space_id=space.id, user_id=owner.id, role=Role.OWNER))
        await self.categories.seed_defaults(space.id)
        if owner.active_space_id is None:
            owner.active_space_id = space.id
            await self.session.flush()
        return space

    async def ensure_personal_space(self, user: User, *, name: str) -> tuple[Space, bool]:
        """Return `(space, created)`; creates the personal space on first call only."""
        existing = await self.spaces.get_personal(user.id)
        if existing is not None:
            if user.active_space_id is None:
                user.active_space_id = existing.id
                await self.session.flush()
            return existing, False
        return await self.create(user, name=name, space_type=SpaceType.PERSONAL), True

    # ------------------------------------------------------------------ read
    async def list_for_user(
        self, user: User, *, include_archived: bool = False, only_archived: bool = False
    ) -> list[SpaceView]:
        rows = await self.spaces.list_for_user(
            user.id, include_archived=include_archived, only_archived=only_archived
        )
        return [
            SpaceView(space=space, role=role, is_active=space.id == user.active_space_id)
            for space, role in rows
        ]

    async def get_for_member(self, user: User, space_id: int) -> tuple[Space, Role]:
        """The space plus the user's role in it; `NotFoundError` if not a member."""
        membership = await self.memberships.get(space_id, user.id)
        space = await self.spaces.get(space_id) if membership else None
        if membership is None or space is None:
            raise NotFoundError(f"space {space_id} not found for user {user.id}")
        return space, membership.role

    async def list_categories(
        self, user: User, space_id: int, *, include_archived: bool = False
    ) -> list[Category]:
        """Categories of a space the user is a member of (any role may look)."""
        space, role = await self.get_for_member(user, space_id)
        ensure_allowed(role, Action.VIEW_SPACE, space.type)
        return list(
            await self.categories.categories.list_for_space(
                space.id, include_archived=include_archived
            )
        )

    async def get_active(self, user: User) -> Space | None:
        if user.active_space_id is None:
            return None
        return await self.spaces.get(user.active_space_id)

    # ------------------------------------------------------------------ update
    async def set_active(self, user: User, space_id: int) -> Space:
        space, role = await self.get_for_member(user, space_id)
        ensure_allowed(role, Action.VIEW_SPACE, space.type)
        if space.is_archived:
            raise SpaceArchivedError(f"space {space_id} is archived")
        user.active_space_id = space.id
        await self.session.flush()
        return space

    async def rename(self, user: User, space_id: int, new_name: str) -> Space:
        space, role = await self.get_for_member(user, space_id)
        ensure_allowed(role, Action.RENAME_SPACE, space.type)
        if space.is_archived:
            raise SpaceArchivedError(f"space {space_id} is archived")
        space.name = normalize_space_name(new_name)
        await self.session.flush()
        return space

    async def _currency_change_target(self, user: User, space_id: int) -> Space:
        space, role = await self.get_for_member(user, space_id)
        ensure_allowed(role, Action.CHANGE_BASE_CURRENCY, space.type)
        if space.is_archived:
            raise SpaceArchivedError(f"space {space_id} is archived")
        records = await TransactionRepository(self.session).count_for_space(space.id)
        if records:
            # Stored base amounts are snapshots in the old currency (never recomputed).
            raise BaseCurrencyLockedError(space.id, records)
        return space

    async def check_base_currency_change(self, user: User, space_id: int) -> Space:
        """Raise if the user may not change the base currency of the space right now."""
        return await self._currency_change_target(user, space_id)

    async def set_base_currency(self, user: User, space_id: int, currency: str) -> Space:
        """Owner/admin only, and only while the space has no (live) records."""
        space = await self._currency_change_target(user, space_id)
        new_currency = normalize_currency(currency)
        if new_currency != space.base_currency:
            # Budget limits were typed in the old currency; they have to be set again.
            await BudgetRepository(self.session).delete_for_space(space.id)
        space.base_currency = new_currency
        await self.session.flush()
        return space

    async def archive(self, user: User, space_id: int) -> Space:
        """Archive a space (owner only, never a personal space).

        Members whose active space it was fall back to their personal space.
        """
        space, role = await self.get_for_member(user, space_id)
        ensure_allowed(role, Action.ARCHIVE_SPACE, space.type)
        if space.is_archived:
            return space
        space.archived_at = datetime.now(UTC)
        await self.session.flush()
        await self.users.reset_active_space_to_personal(space.id)
        # The bulk UPDATE bypasses the identity map; reload the acting user's pointer.
        await self.session.refresh(user, ["active_space_id"])
        return space

    @staticmethod
    def unarchived_or_raise(space: Space) -> None:
        if space.is_archived:
            raise SpaceArchivedError(f"space {space.id} is archived")

    async def set_description(self, user: User, space_id: int, text: str | None) -> Space:
        """Owner/admin; '-' or empty clears it. Used by the AI for space suggestion."""
        space, role = await self.get_for_member(user, space_id)
        ensure_allowed(role, Action.EDIT_DESCRIPTION, space.type)
        self.unarchived_or_raise(space)
        space.description = normalize_description(text)
        await self.session.flush()
        return space

    async def delete(self, user: User, space_id: int) -> DeletedSpace:
        """Delete a space for good (owner only, never a personal space).

        Records, categories, invites, hints and memberships are removed by the DB cascade;
        pending drafts aimed at the space are cancelled; members whose active space it was
        fall back to their personal space.
        """
        space, role = await self.get_for_member(user, space_id)
        ensure_allowed(role, Action.DELETE_SPACE, space.type)
        members = [m.user for m in await self._members(space.id) if m.user.id != user.id]
        result = DeletedSpace(space_id=space.id, name=space.name, members=members)
        await DraftRepository(self.session).cancel_pending_for_space(space.id)
        await self.users.reset_active_space_to_personal(space.id)
        await self.spaces.delete(space)
        await self.session.flush()
        await self.session.refresh(user, ["active_space_id"])
        return result

    # ------------------------------------------------------------------ members
    async def _members(self, space_id: int) -> list[MemberView]:
        return [
            MemberView(user=u, role=m.role, muted=m.notifications_muted, joined_at=m.joined_at)
            for m, u in await self.memberships.list_members(space_id)
        ]

    async def list_members(self, user: User, space_id: int) -> tuple[Space, Role, list[MemberView]]:
        space, role = await self.get_for_member(user, space_id)
        ensure_allowed(role, Action.VIEW_SPACE, space.type)
        return space, role, await self._members(space.id)

    async def get_member(
        self, user: User, space_id: int, member_id: int
    ) -> tuple[Space, Role, MemberView]:
        """(space, the actor's role, the member) — any member may look at any member."""
        space, role, members = await self.list_members(user, space_id)
        member = next((m for m in members if m.user.id == member_id), None)
        if member is None:
            raise NotFoundError(f"user {member_id} is not a member of space {space_id}")
        return space, role, member

    async def member_count(self, space_id: int) -> int:
        return await self.memberships.count(space_id)

    async def _lock_membership(self, space_id: int) -> None:
        """Serialize member management in one space and forget what was read before the lock.

        Without it two concurrent ownership transfers leave two owners, and a role change can
        be decided on a role the actor no longer has.
        """
        await self.spaces.lock(space_id)
        await self.memberships.reload(space_id)

    async def _revoke_invites_of(self, space_id: int, user_id: int) -> None:
        """Links made by someone who may no longer invite must stop working."""
        await InviteRepository(self.session).revoke_by_creator(space_id, user_id, datetime.now(UTC))

    async def _manageable(
        self, user: User, space_id: int, member_id: int, action: Action
    ) -> tuple[Space, Role, MemberView]:
        space, role, member = await self.get_member(user, space_id, member_id)
        ensure_allowed(role, action, space.type)
        if member.user.id == user.id or not can_manage_member(role, member.role):
            raise MemberNotManageableError(f"{role} can't manage {member.role}")
        return space, role, member

    async def change_role(self, user: User, space_id: int, member_id: int, new_role: Role) -> Role:
        """Owner: anyone but themselves; admin: members and viewers, up to admin."""
        await self._lock_membership(space_id)
        space, role, member = await self._manageable(user, space_id, member_id, Action.CHANGE_ROLES)
        self.unarchived_or_raise(space)
        if not can_grant_role(role, new_role):
            raise PermissionDeniedError(role, Action.CHANGE_ROLES, space.type)
        membership = await self.memberships.get(space.id, member.user.id)
        if membership is None:  # pragma: no cover - checked by get_member
            raise NotFoundError("membership vanished")
        membership.role = new_role
        if not is_allowed(new_role, Action.INVITE_MEMBERS, space.type):
            await self._revoke_invites_of(space.id, member.user.id)
        await self.session.flush()
        return new_role

    async def remove_member(self, user: User, space_id: int, member_id: int) -> MemberView:
        await self._lock_membership(space_id)
        space, _role, member = await self._manageable(
            user, space_id, member_id, Action.REMOVE_MEMBERS
        )
        await self._drop_membership(space.id, member.user.id)
        return member

    async def leave(self, user: User, space_id: int) -> Space:
        """Any member except the owner (who has to transfer ownership or delete first)."""
        await self._lock_membership(space_id)
        space, role = await self.get_for_member(user, space_id)
        ensure_allowed(role, Action.LEAVE_SPACE, space.type)
        if role is Role.OWNER:
            raise OwnerCannotLeaveError(f"owner of space {space.id}")
        await self._drop_membership(space.id, user.id)
        await self.session.refresh(user, ["active_space_id"])
        return space

    async def _drop_membership(self, space_id: int, user_id: int) -> None:
        await self.users.reset_active_space_to_personal(space_id, user_id=user_id)
        # Their recurring rules there would create drafts they can no longer save.
        await RecurringRuleRepository(self.session).pause_for_member(
            space_id, user_id, RecurringPauseReason.LEFT_SPACE
        )
        await self._revoke_invites_of(space_id, user_id)
        await self.memberships.remove(space_id, user_id)
        await self.session.flush()

    async def transfer_ownership(self, user: User, space_id: int, new_owner_id: int) -> MemberView:
        """The owner hands the space to another member and becomes an admin."""
        await self._lock_membership(space_id)
        space, role, member = await self.get_member(user, space_id, new_owner_id)
        ensure_allowed(role, Action.TRANSFER_OWNERSHIP, space.type)
        if member.user.id == user.id:
            raise MemberNotManageableError("already the owner")
        new_owner = await self.memberships.get(space.id, member.user.id)
        old_owner = await self.memberships.get(space.id, user.id)
        if new_owner is None or old_owner is None:  # pragma: no cover - checked above
            raise NotFoundError("membership vanished")
        new_owner.role = Role.OWNER
        old_owner.role = Role.ADMIN
        space.owner_id = member.user.id
        await self.session.flush()
        return member

    async def set_muted(self, user: User, space_id: int, muted: bool) -> bool:
        space, role = await self.get_for_member(user, space_id)
        ensure_allowed(role, Action.MUTE_NOTIFICATIONS, space.type)
        membership = await self.memberships.get(space.id, user.id)
        if membership is None:  # pragma: no cover - checked by get_for_member
            raise NotFoundError("membership vanished")
        membership.notifications_muted = muted
        await self.session.flush()
        return muted

    async def is_muted(self, user: User, space_id: int) -> bool:
        membership = await self.memberships.get(space_id, user.id)
        return bool(membership and membership.notifications_muted)

    # ------------------------------------------------------------------ notification targets
    async def record_recipients(self, space: Space, actor_id: int) -> list[User]:
        """Who hears about a new record: the other, non-muted members of a team/trip space."""
        if space.type not in NOTIFYING_SPACE_TYPES or space.is_archived:
            return []
        return [
            m.user for m in await self._members(space.id) if m.user.id != actor_id and not m.muted
        ]

    async def managers(self, space_id: int, *, exclude_user_id: int | None = None) -> list[User]:
        """Owner and admins (e.g. to tell them someone joined)."""
        return [
            m.user
            for m in await self._members(space_id)
            if m.role in (Role.OWNER, Role.ADMIN) and m.user.id != exclude_user_id
        ]

    async def budget_recipients(self, space: Space, actor: User) -> list[User]:
        """Who gets a budget warning: the owner and admins who did not mute the space, plus
        the member whose record crossed the threshold (they just acted, so never muted)."""
        recipients = [
            m.user
            for m in await self._members(space.id)
            if m.role in (Role.OWNER, Role.ADMIN) and not m.muted and m.user.id != actor.id
        ]
        return [actor, *recipients]

    async def all_members(self, space_id: int) -> list[User]:
        return [m.user for m in await self._members(space_id)]
