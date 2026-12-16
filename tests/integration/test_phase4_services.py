"""Phase 4 services against the real DB: members & roles, invites, trips, space suggestion."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.ai.fake import FakeProvider
from app.ai.parser import AIParser
from app.ai.schemas import LLMTransaction
from app.domain.enums import DraftStatus, Role, Source, SpaceType
from app.domain.periods import Period
from app.domain.permissions import PermissionDeniedError
from app.models import Draft, Invite, Membership, Space, SpaceHint, Transaction, User
from app.services import (
    DraftService,
    InviteService,
    ReportService,
    SpaceService,
    TextInputService,
    TransactionService,
    TripService,
)
from app.services.errors import (
    AlreadyMemberError,
    InvalidInputError,
    InviteExpiredError,
    InviteNotFoundError,
    InviteRevokedError,
    InviteUsedUpError,
    MemberNotManageableError,
    NotFoundError,
    OwnerCannotLeaveError,
    SpaceArchivedError,
)
from tests.integration.factories import make_onboarded_user
from tests.integration.test_drafts_transactions import Clock, category_named, parsed

pytestmark = pytest.mark.integration


async def team_with(
    session: AsyncSession, roles: dict[str, Role], *, space_type: SpaceType = SpaceType.TEAM
) -> tuple[Space, User, dict[str, User]]:
    """A shared space owned by a new user, plus one member per given role."""
    owner = await make_onboarded_user(session, first_name="Owner")
    space = await SpaceService(session).create(owner, name="Uy", space_type=space_type)
    users = {}
    for name, role in roles.items():
        users[name] = await make_onboarded_user(session, first_name=name)
        session.add(Membership(space_id=space.id, user_id=users[name].id, role=role))
    await session.flush()
    return space, owner, users


async def role_of(session: AsyncSession, space_id: int, user_id: int) -> Role | None:
    membership = await session.get(Membership, (space_id, user_id), populate_existing=True)
    return membership.role if membership else None


# ============================================================================ members & roles
async def test_list_members_sorted_by_rank(db_session: AsyncSession) -> None:
    space, _owner, u = await team_with(
        db_session, {"Vera": Role.VIEWER, "Adam": Role.ADMIN, "Mona": Role.MEMBER}
    )
    _space, role, members = await SpaceService(db_session).list_members(u["Vera"], space.id)
    assert role is Role.VIEWER
    assert [(m.user.first_name, m.role) for m in members] == [
        ("Owner", Role.OWNER),
        ("Adam", Role.ADMIN),
        ("Mona", Role.MEMBER),
        ("Vera", Role.VIEWER),
    ]


@pytest.mark.parametrize(
    ("actor", "target", "new_role", "allowed"),
    [
        ("owner", "admin", Role.MEMBER, True),
        ("owner", "member", Role.ADMIN, True),
        ("owner", "viewer", Role.MEMBER, True),
        ("admin", "member", Role.VIEWER, True),
        ("admin", "viewer", Role.ADMIN, True),
        ("admin", "admin2", Role.MEMBER, False),  # same rank
        ("admin", "owner", Role.MEMBER, False),
        ("member", "viewer", Role.MEMBER, False),
        ("viewer", "member", Role.VIEWER, False),
        ("owner", "member", Role.OWNER, False),  # ownership only by transfer
    ],
)
async def test_change_role_matrix(
    db_session: AsyncSession, actor: str, target: str, new_role: Role, allowed: bool
) -> None:
    space, owner, u = await team_with(
        db_session,
        {
            "admin": Role.ADMIN,
            "admin2": Role.ADMIN,
            "member": Role.MEMBER,
            "viewer": Role.VIEWER,
        },
    )
    u["owner"] = owner
    service = SpaceService(db_session)
    before = await role_of(db_session, space.id, u[target].id)
    if allowed:
        assert await service.change_role(u[actor], space.id, u[target].id, new_role) is new_role
        assert await role_of(db_session, space.id, u[target].id) is new_role
    else:
        with pytest.raises((PermissionDeniedError, MemberNotManageableError)):
            await service.change_role(u[actor], space.id, u[target].id, new_role)
        assert await role_of(db_session, space.id, u[target].id) is before


async def test_cannot_change_own_role(db_session: AsyncSession) -> None:
    space, owner, _u = await team_with(db_session, {})
    with pytest.raises(MemberNotManageableError):
        await SpaceService(db_session).change_role(owner, space.id, owner.id, Role.ADMIN)


@pytest.mark.parametrize(
    ("actor", "target", "allowed"),
    [
        ("owner", "admin", True),
        ("owner", "viewer", True),
        ("admin", "member", True),
        ("admin", "admin2", False),
        ("admin", "owner", False),
        ("member", "viewer", False),
        ("viewer", "member", False),
    ],
)
async def test_remove_member_matrix(
    db_session: AsyncSession, actor: str, target: str, allowed: bool
) -> None:
    space, owner, u = await team_with(
        db_session,
        {"admin": Role.ADMIN, "admin2": Role.ADMIN, "member": Role.MEMBER, "viewer": Role.VIEWER},
    )
    u["owner"] = owner
    service = SpaceService(db_session)
    if allowed:
        await service.set_active(u[target], space.id)
        removed = await service.remove_member(u[actor], space.id, u[target].id)
        assert removed.user.id == u[target].id
        assert await role_of(db_session, space.id, u[target].id) is None
        await db_session.refresh(u[target])
        personal = await service.spaces.get_personal(u[target].id)
        assert personal is not None
        assert u[target].active_space_id == personal.id  # back to the personal space
    else:
        with pytest.raises((PermissionDeniedError, MemberNotManageableError)):
            await service.remove_member(u[actor], space.id, u[target].id)


async def test_removed_member_loses_access(db_session: AsyncSession) -> None:
    space, owner, u = await team_with(db_session, {"m": Role.MEMBER})
    service = SpaceService(db_session)
    await service.remove_member(owner, space.id, u["m"].id)
    with pytest.raises(NotFoundError):
        await service.get_for_member(u["m"], space.id)
    with pytest.raises(NotFoundError):
        await DraftService(db_session).create(
            u["m"], parsed(), space_id=space.id, source=Source.TEXT
        )


async def test_leave(db_session: AsyncSession) -> None:
    space, owner, u = await team_with(db_session, {"m": Role.MEMBER, "v": Role.VIEWER})
    service = SpaceService(db_session)
    await service.set_active(u["m"], space.id)
    await service.leave(u["m"], space.id)
    assert await role_of(db_session, space.id, u["m"].id) is None
    assert u["m"].active_space_id != space.id
    await service.leave(u["v"], space.id)  # viewers may leave too
    with pytest.raises(OwnerCannotLeaveError):
        await service.leave(owner, space.id)
    personal = await service.spaces.get_personal(owner.id)
    assert personal is not None
    with pytest.raises(PermissionDeniedError):
        await service.leave(owner, personal.id)


async def test_transfer_ownership(db_session: AsyncSession) -> None:
    space, owner, u = await team_with(db_session, {"m": Role.MEMBER, "a": Role.ADMIN})
    service = SpaceService(db_session)
    with pytest.raises(PermissionDeniedError):
        await service.transfer_ownership(u["a"], space.id, u["m"].id)  # admin can't
    with pytest.raises(MemberNotManageableError):
        await service.transfer_ownership(owner, space.id, owner.id)
    await service.transfer_ownership(owner, space.id, u["m"].id)
    assert await role_of(db_session, space.id, u["m"].id) is Role.OWNER
    assert await role_of(db_session, space.id, owner.id) is Role.ADMIN
    assert space.owner_id == u["m"].id
    # The old owner can now leave; the new owner can archive.
    await service.leave(owner, space.id)
    await service.archive(u["m"], space.id)


async def test_transfer_needs_a_member(db_session: AsyncSession) -> None:
    space, owner, _u = await team_with(db_session, {})
    stranger = await make_onboarded_user(db_session)
    with pytest.raises(NotFoundError):
        await SpaceService(db_session).transfer_ownership(owner, space.id, stranger.id)


async def test_description_rules(db_session: AsyncSession) -> None:
    space, owner, u = await team_with(db_session, {"a": Role.ADMIN, "m": Role.MEMBER})
    service = SpaceService(db_session)
    await service.set_description(u["a"], space.id, "  Family   budget ")
    assert space.description == "Family budget"
    await service.set_description(owner, space.id, "-")
    assert space.description is None
    with pytest.raises(PermissionDeniedError):
        await service.set_description(u["m"], space.id, "nope")
    await service.archive(owner, space.id)
    with pytest.raises(SpaceArchivedError):
        await service.set_description(owner, space.id, "late")
    with pytest.raises(SpaceArchivedError):
        await service.change_role(owner, space.id, u["m"].id, Role.VIEWER)


async def test_delete_space(db_session: AsyncSession) -> None:
    space, owner, u = await team_with(db_session, {"a": Role.ADMIN, "m": Role.MEMBER})
    service = SpaceService(db_session)
    await service.set_active(u["m"], space.id)
    view = await DraftService(db_session).create(
        u["m"], parsed(), space_id=space.id, source=Source.TEXT
    )
    tx_draft = await DraftService(db_session).create(
        owner, parsed(), space_id=space.id, source=Source.TEXT
    )
    await TransactionService(db_session).create_from_draft(owner, tx_draft.id)
    await InviteService(db_session).create(owner, space.id)

    with pytest.raises(PermissionDeniedError):
        await service.delete(u["a"], space.id)
    personal = await service.spaces.get_personal(owner.id)
    assert personal is not None
    with pytest.raises(PermissionDeniedError):
        await service.delete(owner, personal.id)

    draft_id, member_id = view.id, u["m"].id
    deleted = await service.delete(owner, space.id)
    assert {m.id for m in deleted.members} == {u["a"].id, u["m"].id}
    space_id = space.id
    db_session.expire_all()
    assert await db_session.get(Space, space_id) is None
    for model in (Transaction, Invite, Membership):
        rows = await db_session.scalars(select(model).where(model.space_id == space_id))
        assert rows.first() is None
    draft = await db_session.get(Draft, draft_id)
    assert draft is not None
    assert draft.status is DraftStatus.CANCELLED
    member = await db_session.get(User, member_id)
    assert member is not None
    assert member.active_space_id is not None
    assert member.active_space_id != space_id


async def test_mute_and_record_recipients(db_session: AsyncSession) -> None:
    space, owner, u = await team_with(
        db_session, {"a": Role.ADMIN, "m": Role.MEMBER, "v": Role.VIEWER}
    )
    service = SpaceService(db_session)
    recipients = await service.record_recipients(space, u["m"].id)
    assert {r.id for r in recipients} == {owner.id, u["a"].id, u["v"].id}

    assert await service.set_muted(u["v"], space.id, True) is True
    assert await service.is_muted(u["v"], space.id)
    recipients = await service.record_recipients(space, u["m"].id)
    assert {r.id for r in recipients} == {owner.id, u["a"].id}
    await service.set_muted(u["v"], space.id, False)
    assert not await service.is_muted(u["v"], space.id)

    personal = await service.spaces.get_personal(owner.id)
    assert personal is not None
    assert await service.record_recipients(personal, 0) == []
    with pytest.raises(PermissionDeniedError):
        await service.set_muted(owner, personal.id, True)


@pytest.mark.parametrize(
    ("space_type", "notifies"),
    [(SpaceType.TEAM, True), (SpaceType.TRIP, True), (SpaceType.PROJECT, False)],
)
async def test_which_space_types_notify(
    db_session: AsyncSession, space_type: SpaceType, notifies: bool
) -> None:
    space, _owner, u = await team_with(db_session, {"m": Role.MEMBER}, space_type=space_type)
    recipients = await SpaceService(db_session).record_recipients(space, u["m"].id)
    assert bool(recipients) is notifies


async def test_managers(db_session: AsyncSession) -> None:
    space, owner, u = await team_with(db_session, {"a": Role.ADMIN, "m": Role.MEMBER})
    managers = await SpaceService(db_session).managers(space.id, exclude_user_id=u["a"].id)
    assert [m.id for m in managers] == [owner.id]


# ============================================================================ invites
async def test_create_invite_rules(db_session: AsyncSession) -> None:
    space, owner, u = await team_with(db_session, {"a": Role.ADMIN, "m": Role.MEMBER})
    service = InviteService(db_session)
    invite = await service.create(owner, space.id, role=Role.ADMIN, max_uses=5)
    assert invite.uses == 0
    assert invite.max_uses == 5
    assert len(invite.token) == 32
    assert await service.create(u["a"], space.id, role=Role.ADMIN)  # admin may invite admins
    with pytest.raises(PermissionDeniedError):
        await service.create(u["m"], space.id)
    with pytest.raises(PermissionDeniedError):
        await service.create(owner, space.id, role=Role.OWNER)
    with pytest.raises(InvalidInputError):
        await service.create(owner, space.id, max_uses=0)
    with pytest.raises(InvalidInputError):
        await service.create(owner, space.id, expires_in=timedelta(days=365))
    personal = await SpaceService(db_session).spaces.get_personal(owner.id)
    assert personal is not None
    with pytest.raises(PermissionDeniedError):
        await service.create(owner, personal.id)


async def test_list_and_revoke(db_session: AsyncSession) -> None:
    clock = Clock()
    space, owner, u = await team_with(db_session, {"a": Role.ADMIN, "m": Role.MEMBER})
    service = InviteService(db_session, clock=clock)
    first = await service.create(owner, space.id)
    second = await service.create(u["a"], space.id, expires_in=timedelta(days=1))
    _space, invites = await service.list_active(owner, space.id)
    assert {i.id for i in invites} == {first.id, second.id}
    with pytest.raises(PermissionDeniedError):
        await service.list_active(u["m"], space.id)
    with pytest.raises(PermissionDeniedError):
        await service.revoke(u["m"], first.id)

    await service.revoke(u["a"], first.id)
    revoked_at = first.revoked_at
    await service.revoke(owner, first.id)  # idempotent
    assert first.revoked_at == revoked_at
    clock.now += timedelta(days=2)  # the second one expired
    _space, invites = await service.list_active(owner, space.id)
    assert invites == []
    with pytest.raises(NotFoundError):
        await service.revoke(owner, 10**9)


async def test_accept_invite(db_session: AsyncSession) -> None:
    space, owner, u = await team_with(db_session, {"a": Role.ADMIN})
    invite = await InviteService(db_session).create(owner, space.id, role=Role.VIEWER)
    joiner = await make_onboarded_user(db_session, first_name="New")

    result = await InviteService(db_session).accept(joiner, invite.token)

    assert result.space.id == space.id
    assert result.role is Role.VIEWER
    assert {m.id for m in result.notify} == {owner.id, u["a"].id}
    assert await role_of(db_session, space.id, joiner.id) is Role.VIEWER
    assert joiner.active_space_id == space.id
    assert invite.uses == 1
    with pytest.raises(AlreadyMemberError) as info:
        await InviteService(db_session).accept(joiner, invite.token)
    assert info.value.space_name == "Uy"
    assert invite.uses == 1  # a second tap doesn't cost a use


@pytest.mark.parametrize(
    ("setup", "error"),
    [
        ("expired", InviteExpiredError),
        ("revoked", InviteRevokedError),
        ("used_up", InviteUsedUpError),
        ("archived", InviteNotFoundError),
        ("unknown", InviteNotFoundError),
    ],
)
async def test_invite_failures(
    db_session: AsyncSession, setup: str, error: type[Exception]
) -> None:
    clock = Clock()
    space, owner, _u = await team_with(db_session, {})
    service = InviteService(db_session, clock=clock)
    invite = await service.create(owner, space.id, max_uses=1, expires_in=timedelta(days=1))
    token = invite.token
    if setup == "expired":
        clock.now += timedelta(days=1, seconds=1)
    elif setup == "revoked":
        await service.revoke(owner, invite.id)
    elif setup == "used_up":
        await service.accept(await make_onboarded_user(db_session), token)
    elif setup == "archived":
        await SpaceService(db_session).archive(owner, space.id)
    else:
        token = "x" * 32
    joiner = await make_onboarded_user(db_session)
    with pytest.raises(error):
        await service.accept(joiner, token)
    assert await role_of(db_session, space.id, joiner.id) is None


async def test_already_member_wins_over_expired(db_session: AsyncSession) -> None:
    clock = Clock()
    space, owner, _u = await team_with(db_session, {})
    invite = await InviteService(db_session, clock=clock).create(owner, space.id)
    clock.now += timedelta(days=30)
    with pytest.raises(AlreadyMemberError):
        await InviteService(db_session, clock=clock).accept(owner, invite.token)


async def test_concurrent_joins_never_overshoot_max_uses(db_engine: AsyncEngine) -> None:
    """Five users race for a 2-use invite on separate connections with real commits."""
    created: list[int] = []
    async with AsyncSession(db_engine, expire_on_commit=False) as session:
        owner = await make_onboarded_user(session, first_name="Racer")
        space = await SpaceService(session).create(owner, name="Race", space_type=SpaceType.TEAM)
        invite = await InviteService(session).create(owner, space.id, max_uses=2)
        joiners = [await make_onboarded_user(session) for _ in range(5)]
        await session.commit()
        created = [owner.id, *(j.id for j in joiners)]
    token, space_id = invite.token, space.id

    async def join(user_id: int) -> str:
        async with AsyncSession(db_engine, expire_on_commit=False) as session:
            user = await session.get(User, user_id)
            assert user is not None
            try:
                await InviteService(session).accept(user, token)
            except InviteUsedUpError:
                await session.rollback()
                return "used_up"
            await session.commit()
            return "joined"

    try:
        results = await asyncio.gather(*(join(j.id) for j in joiners))
        assert sorted(results) == ["joined", "joined", "used_up", "used_up", "used_up"]
        async with AsyncSession(db_engine) as session:
            stored = await session.scalar(select(Invite).where(Invite.token == token))
            assert stored is not None
            assert stored.uses == 2
            members = (
                await session.scalars(select(Membership).where(Membership.space_id == space_id))
            ).all()
            assert len(members) == 3  # owner + two winners
    finally:
        async with AsyncSession(db_engine) as session:  # committed data: clean up
            await session.execute(delete(Space).where(Space.owner_id.in_(created)))
            await session.execute(delete(User).where(User.id.in_(created)))
            await session.commit()


async def test_same_user_double_join_costs_one_use(db_engine: AsyncEngine) -> None:
    created: list[int] = []
    async with AsyncSession(db_engine, expire_on_commit=False) as session:
        owner = await make_onboarded_user(session, first_name="Twice")
        space = await SpaceService(session).create(owner, name="Twice", space_type=SpaceType.TEAM)
        invite = await InviteService(session).create(owner, space.id, max_uses=5)
        joiner = await make_onboarded_user(session)
        await session.commit()
        created = [owner.id, joiner.id]

    async def join() -> str:
        async with AsyncSession(db_engine, expire_on_commit=False) as session:
            user = await session.get(User, joiner.id)
            assert user is not None
            try:
                await InviteService(session).accept(user, invite.token)
            except AlreadyMemberError:
                await session.rollback()
                return "already"
            await session.commit()
            return "joined"

    try:
        results = await asyncio.gather(join(), join())
        assert sorted(results) == ["already", "joined"]
        async with AsyncSession(db_engine) as session:
            stored = await session.scalar(select(Invite).where(Invite.id == invite.id))
            assert stored is not None
            assert stored.uses == 1
    finally:
        async with AsyncSession(db_engine) as session:
            await session.execute(delete(Space).where(Space.owner_id.in_(created)))
            await session.execute(delete(User).where(User.id.in_(created)))
            await session.commit()


# ---------------------------------------------------------------- links and their creator's rights
async def test_removed_admin_cannot_rejoin_with_their_own_link(db_session: AsyncSession) -> None:
    space, owner, u = await team_with(db_session, {"Adam": Role.ADMIN})
    invite = await InviteService(db_session).create(u["Adam"], space.id, role=Role.ADMIN)
    await SpaceService(db_session).remove_member(owner, space.id, u["Adam"].id)
    with pytest.raises(InviteRevokedError):
        await InviteService(db_session).accept(u["Adam"], invite.token)
    assert await role_of(db_session, space.id, u["Adam"].id) is None


async def test_leaving_or_demotion_revokes_only_own_links(db_session: AsyncSession) -> None:
    space, owner, u = await team_with(db_session, {"Adam": Role.ADMIN, "Bek": Role.ADMIN})
    invites, spaces = InviteService(db_session), SpaceService(db_session)
    kept = await invites.create(owner, space.id)
    adams = await invites.create(u["Adam"], space.id)
    beks = await invites.create(u["Bek"], space.id)
    await spaces.leave(u["Adam"], space.id)
    await spaces.change_role(owner, space.id, u["Bek"].id, Role.MEMBER)

    guest = await make_onboarded_user(db_session)
    for dead in (adams, beks):
        with pytest.raises(InviteRevokedError):
            await invites.accept(guest, dead.token)
    _space, active = await invites.list_active(owner, space.id)
    assert [i.id for i in active] == [kept.id]
    assert (await invites.accept(guest, kept.token)).role is Role.MEMBER


async def test_link_needs_its_creators_rights_when_used(db_session: AsyncSession) -> None:
    """Second layer: refused even when the link itself was never revoked."""
    space, _owner, u = await team_with(db_session, {"Adam": Role.ADMIN})
    invite = await InviteService(db_session).create(u["Adam"], space.id)
    membership = await db_session.get(Membership, (space.id, u["Adam"].id))
    assert membership is not None
    membership.role = Role.VIEWER
    await db_session.flush()
    with pytest.raises(InviteRevokedError):
        await InviteService(db_session).accept(await make_onboarded_user(db_session), invite.token)


# ============================================================================ trips
async def test_trip_auto_archive_and_summary_is_idempotent(db_session: AsyncSession) -> None:
    clock = Clock(datetime(2026, 12, 20, 12, 0, tzinfo=UTC))
    owner = await make_onboarded_user(db_session, first_name="Ali")
    friend = await make_onboarded_user(db_session, first_name="Vali")
    spaces = SpaceService(db_session)
    trip = await spaces.create(
        owner,
        name="Samarqand",
        space_type=SpaceType.TRIP,
        starts_at=datetime(2026, 12, 15, 19, tzinfo=UTC),
        ends_at=datetime(2026, 12, 19, 19, tzinfo=UTC),
    )
    running = await spaces.create(
        owner,
        name="Later",
        space_type=SpaceType.TRIP,
        starts_at=datetime(2026, 12, 15, 19, tzinfo=UTC),
        ends_at=datetime(2026, 12, 25, 19, tzinfo=UTC),
    )
    db_session.add(Membership(space_id=trip.id, user_id=friend.id, role=Role.MEMBER))
    await db_session.flush()
    await spaces.set_active(friend, trip.id)

    food = await category_named(db_session, trip.id, "Groceries")
    for user, amount in ((owner, "100000"), (friend, "50000"), (owner, "30000")):
        view = await DraftService(db_session).create(
            user,
            parsed(amount=Decimal(amount), category_id=food),
            space_id=trip.id,
            source=Source.TEXT,
        )
        await TransactionService(db_session).create_from_draft(user, view.id)

    summaries = await TripService(db_session, clock=clock).archive_finished()

    assert [s.space.id for s in summaries] == [trip.id]
    summary = summaries[0]
    assert trip.archived_at == clock.now
    assert running.archived_at is None
    assert summary.expense_minor == 18_000_000
    assert summary.count == 3
    assert summary.expenses[0].category is not None
    assert summary.expenses[0].category.name_en == "Groceries"
    assert [(m.user.id if m.user else None, m.total_minor) for m in summary.by_member] == [
        (owner.id, 13_000_000),
        (friend.id, 5_000_000),
    ]
    assert {m.id for m in summary.members} == {owner.id, friend.id}
    await db_session.refresh(friend)
    assert friend.active_space_id != trip.id  # back to the personal space

    assert await TripService(db_session, clock=clock).archive_finished() == []  # idempotent
    with pytest.raises(SpaceArchivedError):
        await DraftService(db_session).create(owner, parsed(), space_id=trip.id, source=Source.TEXT)


async def test_trip_without_records_still_summarized(db_session: AsyncSession) -> None:
    clock = Clock(datetime(2026, 12, 20, tzinfo=UTC))
    owner = await make_onboarded_user(db_session)
    await SpaceService(db_session).create(
        owner, name="Empty", space_type=SpaceType.TRIP, ends_at=datetime(2026, 12, 19, tzinfo=UTC)
    )
    [summary] = await TripService(db_session, clock=clock).archive_finished()
    assert summary.count == 0
    assert summary.by_member == []
    assert summary.expense_minor == 0


# ============================================================================ suggestion
async def save_text(session: AsyncSession, user: User, text: str, space_id: int) -> None:
    """Save `text` into `space_id` (moving the draft there first, like the 📂 picker)."""
    result = await TextInputService(session, AIParser(None, None)).handle(user, text)
    drafts = DraftService(session)
    for view in result.drafts:
        if view.space.id != space_id:
            await drafts.set_space(user, view.id, space_id)
        await TransactionService(session).create_from_draft(user, view.id)


async def suggest(session: AsyncSession, user: User, text: str, parser: AIParser | None = None):  # type: ignore[no-untyped-def]
    result = await TextInputService(session, parser or AIParser(None, None)).handle(user, text)
    return result.drafts


async def test_hint_rule_kicks_in_after_three_saves(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    team = await SpaceService(db_session).create(user, name="Uy", space_type=SpaceType.TEAM)
    personal_id = user.active_space_id
    assert personal_id is not None
    assert personal_id != team.id

    for _ in range(2):
        await save_text(db_session, user, "korzinka 50k", team.id)
    [draft] = await suggest(db_session, user, "korzinka 70k")
    assert draft.space.id == personal_id  # only 2 hits: active space

    await save_text(db_session, user, "korzinka 50k", team.id)
    [draft] = await suggest(db_session, user, "korzinka 70k")
    assert draft.space.id == team.id  # 3 hits, 100 %
    assert draft.payload.confidence.space >= 0.9


async def test_hint_rule_needs_eighty_percent(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    team = await SpaceService(db_session).create(user, name="Uy", space_type=SpaceType.TEAM)
    project = await SpaceService(db_session).create(user, name="Ish", space_type=SpaceType.PROJECT)
    for space_id, hits in ((team.id, 3), (project.id, 1)):
        db_session.add(
            SpaceHint(user_id=user.id, merchant_normalized="evos", space_id=space_id, hits=hits)
        )
    await db_session.flush()
    [draft] = await suggest(db_session, user, "evos 45k")
    assert draft.space.id == user.active_space_id  # 75 % < 80 %

    hint = await db_session.get(SpaceHint, (user.id, "evos", team.id))
    assert hint is not None
    hint.hits = 4  # 4 / 5 = 80 %
    await db_session.flush()
    [draft] = await suggest(db_session, user, "evos 45k")
    assert draft.space.id == team.id


async def test_fast_path_gets_a_keyword_category_until_the_user_teaches_another(
    db_session: AsyncSession,
) -> None:
    user = await make_onboarded_user(db_session)
    space_id = user.active_space_id
    assert space_id is not None
    transport = await category_named(db_session, space_id, "Transport")
    [draft] = await suggest(db_session, user, "taksi kecha 25k")
    assert draft.payload.category_id == transport
    assert draft.payload.occurred_at is not None

    other = await category_named(db_session, space_id, "Other expenses")
    db_session.add(
        SpaceHint(
            user_id=user.id,
            merchant_normalized="taksi",
            space_id=space_id,
            category_id=other,
            hits=3,
        )
    )
    await db_session.flush()
    [draft] = await suggest(db_session, user, "taksi 25k")
    assert draft.payload.category_id == other


async def test_hint_brings_its_category(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    team = await SpaceService(db_session).create(user, name="Uy", space_type=SpaceType.TEAM)
    food = await category_named(db_session, team.id, "Groceries")
    db_session.add(
        SpaceHint(
            user_id=user.id, merchant_normalized="evos", space_id=team.id, hits=5, category_id=food
        )
    )
    await db_session.flush()
    [draft] = await suggest(db_session, user, "evos 45k")
    assert draft.space.id == team.id
    assert draft.category is not None
    assert draft.category.id == food


async def test_archived_and_read_only_spaces_are_never_suggested(db_session: AsyncSession) -> None:
    space, _owner, u = await team_with(db_session, {"v": Role.VIEWER})
    viewer = u["v"]
    trip = await SpaceService(db_session).create(viewer, name="Trip", space_type=SpaceType.TRIP)
    for space_id in (space.id, trip.id):
        db_session.add(
            SpaceHint(user_id=viewer.id, merchant_normalized="evos", space_id=space_id, hits=10)
        )
    await db_session.flush()
    await SpaceService(db_session).archive(viewer, trip.id)
    [draft] = await suggest(db_session, viewer, "evos 45k")
    assert draft.space.id == viewer.active_space_id  # viewer-only + archived: active space


async def test_explicit_mention_beats_hint(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    team = await SpaceService(db_session).create(user, name="Uy", space_type=SpaceType.TEAM)
    trip = await SpaceService(db_session).create(user, name="Trip", space_type=SpaceType.TRIP)
    db_session.add(
        SpaceHint(user_id=user.id, merchant_normalized="evos", space_id=team.id, hits=10)
    )
    await db_session.flush()
    [draft] = await suggest(db_session, user, "evos 45k for the trip")
    assert draft.space.id == trip.id
    assert draft.payload.confidence.space == 1.0


def llm_parser(space_id: int | None) -> AIParser:
    return AIParser(
        FakeProvider(
            [
                LLMTransaction(
                    kind="expense",
                    amount="300000",
                    currency="UZS",
                    merchant="Hotel",
                    space_id=space_id,
                ),
                LLMTransaction(
                    kind="expense",
                    amount="45000",
                    currency="UZS",
                    merchant="Evos",
                    space_id=space_id,
                ),
            ]
        ),
        None,
    )


async def test_order_hint_then_llm_then_active(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    team = await SpaceService(db_session).create(user, name="Uy", space_type=SpaceType.TEAM)
    trip = await SpaceService(db_session).create(
        user, name="Samarqand", space_type=SpaceType.TRIP, description="Samarkand trip"
    )
    db_session.add(SpaceHint(user_id=user.id, merchant_normalized="evos", space_id=team.id, hits=3))
    await db_session.flush()
    message = "mehmonxona uch yuz ming, evosda qirq besh ming"

    hotel, evos = await suggest(db_session, user, message, llm_parser(trip.id))
    assert hotel.space.id == trip.id  # LLM suggestion (no hint for "hotel")
    assert evos.space.id == team.id  # the learned rule wins over the LLM

    hotel, evos = await suggest(db_session, user, message, llm_parser(None))
    assert hotel.space.id == user.active_space_id  # nothing else: active space
    assert evos.space.id == team.id


async def test_llm_gets_space_types_and_descriptions(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    await SpaceService(db_session).create(
        user, name="Samarqand", space_type=SpaceType.TRIP, description="Samarkand trip"
    )
    provider = FakeProvider([])
    await TextInputService(db_session, AIParser(provider, None)).handle(user, "hotel uchun pul")
    [request] = provider.requests
    trip = next(s for s in request.spaces if s.name == "Samarqand")
    assert trip.type is SpaceType.TRIP
    assert trip.description == "Samarkand trip"


async def test_active_space_not_writable_falls_back(db_session: AsyncSession) -> None:
    space, _owner, u = await team_with(db_session, {"v": Role.VIEWER})
    viewer = u["v"]
    await SpaceService(db_session).set_active(viewer, space.id)
    [draft] = await suggest(db_session, viewer, "taksi 25k")
    personal = await SpaceService(db_session).spaces.get_personal(viewer.id)
    assert personal is not None
    assert draft.space.id == personal.id


# ============================================================================ who added it
async def test_authors_in_shared_spaces_only(db_session: AsyncSession) -> None:
    space, owner, u = await team_with(db_session, {"m": Role.MEMBER})
    for user in (owner, u["m"]):
        view = await DraftService(db_session).create(
            user, parsed(amount=Decimal(20000)), space_id=space.id, source=Source.TEXT
        )
        saved = await TransactionService(db_session).create_from_draft(user, view.id)
        assert saved.author is not None
        assert saved.author.id == user.id
    recent = await TransactionService(db_session).list_recent(owner, space.id)
    assert {v.author.first_name for v in recent if v.author} == {"Owner", "m"}
    single = await TransactionService(db_session).get(owner, recent[0].id)
    assert single.author is not None

    report = await ReportService(db_session).build(owner, Period.MONTH, space_id=space.id)
    assert sorted(line.total_minor for line in report.by_member) == [2_000_000, 2_000_000]

    personal_id = owner.active_space_id
    assert personal_id is not None
    view = await DraftService(db_session).create(
        owner, parsed(), space_id=personal_id, source=Source.TEXT
    )
    saved = await TransactionService(db_session).create_from_draft(owner, view.id)
    assert saved.author is None
    report = await ReportService(db_session).build(owner, Period.MONTH, space_id=personal_id)
    assert report.by_member == []
