"""Space use-cases. Every state change is permission-checked here (app.domain.permissions)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.domain.enums import Role, SpaceType
from app.domain.money import normalize_currency
from app.domain.permissions import Action, ensure_allowed
from app.domain.spaces import normalize_space_name
from app.models import Membership, Space, User
from app.repositories import (
    MembershipRepository,
    SpaceRepository,
    TransactionRepository,
    UserRepository,
)
from app.services.categories import CategoryService
from app.services.errors import (
    BaseCurrencyLockedError,
    ConflictError,
    NotFoundError,
    ServiceError,
    SpaceArchivedError,
)


@dataclass(frozen=True, slots=True)
class SpaceView:
    """A space as seen by one user."""

    space: Space
    role: Role
    is_active: bool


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
    async def list_for_user(self, user: User, *, include_archived: bool = False) -> list[SpaceView]:
        rows = await self.spaces.list_for_user(user.id, include_archived=include_archived)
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
        space.base_currency = normalize_currency(currency)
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
