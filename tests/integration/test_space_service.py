from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import Role, SpaceType, TransactionKind
from app.domain.money import UnknownCurrencyError
from app.domain.permissions import PermissionDeniedError
from app.domain.spaces import InvalidSpaceNameError
from app.models import Membership
from app.services import CategoryService, SpaceService
from app.services.errors import ConflictError, NotFoundError, ServiceError, SpaceArchivedError
from tests.integration.factories import make_user

pytestmark = pytest.mark.integration


async def _add_member(session: AsyncSession, space_id: int, user_id: int, role: Role) -> None:
    session.add(Membership(space_id=space_id, user_id=user_id, role=role))
    await session.flush()


async def test_ensure_personal_space_creates_once(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    service = SpaceService(db_session, default_currency="UZS")

    space, created = await service.ensure_personal_space(user, name="Shaxsiy")
    same, created_again = await service.ensure_personal_space(user, name="Other")

    assert created is True
    assert created_again is False
    assert same.id == space.id
    assert space.type is SpaceType.PERSONAL
    assert space.base_currency == "UZS"
    assert space.owner_id == user.id
    assert user.active_space_id == space.id
    _, role = await service.get_for_member(user, space.id)
    assert role is Role.OWNER


async def test_ensure_personal_space_restores_missing_active(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    service = SpaceService(db_session)
    space, _ = await service.ensure_personal_space(user, name="P")
    user.active_space_id = None
    await db_session.flush()
    await service.ensure_personal_space(user, name="P")
    assert user.active_space_id == space.id


async def test_second_personal_space_is_rejected(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    service = SpaceService(db_session)
    await service.ensure_personal_space(user, name="P")
    with pytest.raises(ConflictError):
        await service.create(user, name="P2", space_type=SpaceType.PERSONAL)


async def test_create_seeds_default_categories(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    space = await SpaceService(db_session).create(user, name="Uy", space_type=SpaceType.TEAM)
    categories = CategoryService(db_session)
    expenses = await categories.list_for_space(space.id, kind=TransactionKind.EXPENSE)
    incomes = await categories.list_for_space(space.id, kind=TransactionKind.INCOME)
    assert len(expenses) == 13
    assert len(incomes) == 4
    assert all(c.is_default for c in [*expenses, *incomes])


async def test_create_validates_input(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    service = SpaceService(db_session)
    with pytest.raises(InvalidSpaceNameError):
        await service.create(user, name="   ", space_type=SpaceType.TEAM)
    with pytest.raises(UnknownCurrencyError):
        await service.create(user, name="X", space_type=SpaceType.TEAM, base_currency="ABC")
    now = datetime.now(UTC)
    with pytest.raises(ServiceError):
        await service.create(
            user, name="T", space_type=SpaceType.TRIP, starts_at=now, ends_at=now - timedelta(1)
        )


async def test_create_normalizes_currency_and_keeps_active(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    service = SpaceService(db_session)
    personal, _ = await service.ensure_personal_space(user, name="P")
    trip = await service.create(user, name="Trip", space_type=SpaceType.TRIP, base_currency="usd")
    assert trip.base_currency == "USD"
    assert user.active_space_id == personal.id  # creating a space does not switch to it


async def test_list_for_user(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    other = await make_user(db_session)
    service = SpaceService(db_session)
    team = await service.create(user, name="Team", space_type=SpaceType.TEAM)
    personal, _ = await service.ensure_personal_space(user, name="P")
    foreign = await service.create(other, name="Foreign", space_type=SpaceType.TEAM)
    shared = await service.create(other, name="Shared", space_type=SpaceType.TRIP)
    await _add_member(db_session, shared.id, user.id, Role.VIEWER)

    views = await service.list_for_user(user)

    # personal first, then by creation order; spaces of others only when a member
    assert [v.space.id for v in views] == [personal.id, team.id, shared.id]
    assert foreign.id not in [v.space.id for v in views]
    assert [v.role for v in views] == [Role.OWNER, Role.OWNER, Role.VIEWER]
    # `team` was created first, so it became the active space
    assert [v.is_active for v in views] == [False, True, False]


async def test_set_active(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    other = await make_user(db_session)
    service = SpaceService(db_session)
    personal, _ = await service.ensure_personal_space(user, name="P")
    team = await service.create(user, name="Team", space_type=SpaceType.TEAM)
    foreign = await service.create(other, name="Foreign", space_type=SpaceType.TEAM)

    await service.set_active(user, team.id)
    assert user.active_space_id == team.id
    assert (await service.get_active(user)) == team

    with pytest.raises(NotFoundError):
        await service.set_active(user, foreign.id)
    with pytest.raises(NotFoundError):
        await service.set_active(user, 999_999_999)
    assert user.active_space_id == team.id

    await service.archive(user, team.id)
    assert user.active_space_id == personal.id
    with pytest.raises(SpaceArchivedError):
        await service.set_active(user, team.id)


async def test_rename_permissions(db_session: AsyncSession) -> None:
    owner = await make_user(db_session)
    admin = await make_user(db_session)
    member = await make_user(db_session)
    service = SpaceService(db_session)
    team = await service.create(owner, name="Team", space_type=SpaceType.TEAM)
    await _add_member(db_session, team.id, admin.id, Role.ADMIN)
    await _add_member(db_session, team.id, member.id, Role.MEMBER)

    assert (await service.rename(owner, team.id, "  Uy  ")).name == "Uy"
    assert (await service.rename(admin, team.id, "Oila")).name == "Oila"
    with pytest.raises(PermissionDeniedError):
        await service.rename(member, team.id, "Hack")
    with pytest.raises(InvalidSpaceNameError):
        await service.rename(owner, team.id, "")
    outsider = await make_user(db_session)
    with pytest.raises(NotFoundError):
        await service.rename(outsider, team.id, "X")

    await service.archive(owner, team.id)
    with pytest.raises(SpaceArchivedError):
        await service.rename(owner, team.id, "Late")


async def test_personal_space_can_be_renamed_but_not_archived(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    service = SpaceService(db_session)
    personal, _ = await service.ensure_personal_space(user, name="P")
    assert (await service.rename(user, personal.id, "Mine")).name == "Mine"
    with pytest.raises(PermissionDeniedError):
        await service.archive(user, personal.id)
    assert personal.archived_at is None


async def test_archive(db_session: AsyncSession) -> None:
    owner = await make_user(db_session)
    admin = await make_user(db_session)
    service = SpaceService(db_session)
    owner_personal, _ = await service.ensure_personal_space(owner, name="P")
    admin_personal, _ = await service.ensure_personal_space(admin, name="P")
    team = await service.create(owner, name="Team", space_type=SpaceType.TEAM)
    await _add_member(db_session, team.id, admin.id, Role.ADMIN)
    await service.set_active(owner, team.id)
    await service.set_active(admin, team.id)

    with pytest.raises(PermissionDeniedError):
        await service.archive(admin, team.id)

    archived = await service.archive(owner, team.id)
    assert archived.archived_at is not None
    assert archived.archived_at.tzinfo is not None
    # every member whose active space it was falls back to their personal space
    assert owner.active_space_id == owner_personal.id
    await db_session.refresh(admin)
    assert admin.active_space_id == admin_personal.id

    # hidden from the default list, visible with include_archived
    assert team.id not in [v.space.id for v in await service.list_for_user(owner)]
    all_views = await service.list_for_user(owner, include_archived=True)
    assert team.id in [v.space.id for v in all_views]

    # idempotent
    again = await service.archive(owner, team.id)
    assert again.archived_at == archived.archived_at
