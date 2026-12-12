"""Double taps and concurrent requests on separate connections with real commits.

`overlap` makes the bad interleaving deterministic: the second request runs while the first one
has done its work but not committed yet. Without row locks both would succeed.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.domain.enums import DraftStatus, RecurringFrequency, Role, Source, SpaceType
from app.domain.permissions import PermissionDeniedError
from app.models import Draft, Membership, RecurringRule, Space, SpaceHint, Transaction, User
from app.services import DraftService, SpaceService, TransactionService
from app.services.errors import MemberNotManageableError, ServiceError
from app.services.forward_batches import ForwardBatchService
from app.services.recurring import RecurringService
from tests.integration.factories import make_onboarded_user
from tests.integration.test_drafts_transactions import parsed

pytestmark = pytest.mark.integration

Action = Callable[[AsyncSession, User], Awaitable[Any]]


@dataclass
class World:
    engine: AsyncEngine
    user_ids: list[int] = field(default_factory=list)

    def session(self) -> AsyncSession:
        return AsyncSession(self.engine, expire_on_commit=False, autoflush=False)

    async def user(self, session: AsyncSession, name: str = "Racer") -> User:
        user = await make_onboarded_user(session, first_name=name)
        self.user_ids.append(user.id)
        return user

    async def overlap(self, *requests: tuple[int, Action]) -> list[str]:
        """Run two requests so that the first commits only after the second had its chance to
        read. Returns "ok" or the error name of each."""
        (first_id, first), (second_id, second) = requests
        first_done, release = asyncio.Event(), asyncio.Event()

        async def run(user_id: int, action: Action, *, leads: bool) -> str:
            async with self.session() as session:
                user = await session.get(User, user_id)
                assert user is not None
                if not leads:
                    await first_done.wait()
                try:
                    await action(session, user)
                except (ServiceError, PermissionDeniedError) as exc:
                    await session.rollback()
                    return type(exc).__name__
                finally:
                    if leads:
                        first_done.set()
                if leads:
                    await release.wait()
                await session.commit()
                return "ok"

        leader = asyncio.create_task(run(first_id, first, leads=True))
        follower = asyncio.create_task(run(second_id, second, leads=False))
        # Without a lock the follower finishes here; with one it is waiting for the leader.
        await asyncio.wait({follower}, timeout=0.5)
        release.set()
        async with asyncio.timeout(10):
            return [await leader, await follower]


@pytest.fixture
async def world(db_engine: AsyncEngine) -> AsyncIterator[World]:
    w = World(db_engine)
    yield w
    async with w.session() as session:  # committed data: clean up
        await session.execute(delete(Space).where(Space.owner_id.in_(w.user_ids)))
        await session.execute(delete(User).where(User.id.in_(w.user_ids)))
        await session.commit()


async def _draft(w: World, session: AsyncSession, user: User) -> int:
    view = await DraftService(session).create(
        user, parsed(), space_id=user.active_space_id or 0, source=Source.TEXT
    )
    return view.id


async def _count(w: World, model: Any, *where: Any) -> int:
    async with w.session() as session:
        stmt = select(func.count()).select_from(model).where(*where)
        return int((await session.execute(stmt)).scalar_one())


async def test_double_save_creates_one_record(world: World) -> None:
    async with world.session() as session:
        user = await world.user(session)
        draft_id = await _draft(world, session, user)
        await session.commit()

    async def save(session: AsyncSession, actor: User) -> None:
        await TransactionService(session).create_from_draft(actor, draft_id)

    assert await world.overlap((user.id, save), (user.id, save)) == ["ok", "DraftClosedError"]
    assert await _count(world, Transaction, Transaction.created_by == user.id) == 1


async def test_cancel_during_save_is_refused(world: World) -> None:
    async with world.session() as session:
        user = await world.user(session)
        draft_id = await _draft(world, session, user)
        await session.commit()

    async def save(session: AsyncSession, actor: User) -> None:
        await TransactionService(session).create_from_draft(actor, draft_id)

    async def cancel(session: AsyncSession, actor: User) -> None:
        await DraftService(session).cancel(actor, draft_id)

    assert await world.overlap((user.id, save), (user.id, cancel)) == ["ok", "DraftClosedError"]
    async with world.session() as session:
        draft = await session.get(Draft, draft_id)
        assert draft is not None
        assert draft.status is DraftStatus.SAVED


async def test_double_save_all_saves_each_draft_once(world: World) -> None:
    async with world.session() as session:
        user = await world.user(session)
        ids = [await _draft(world, session, user) for _ in range(3)]
        batch_id = await ForwardBatchService(session).create_batch(user, ids)
        await session.commit()

    async def save_all(session: AsyncSession, actor: User) -> None:
        await ForwardBatchService(session).save_all(actor, batch_id)

    assert await world.overlap((user.id, save_all), (user.id, save_all)) == ["ok", "ok"]
    assert await _count(world, Transaction, Transaction.created_by == user.id) == 3


async def test_double_undo_forgets_one_hint_hit(world: World) -> None:
    async with world.session() as session:
        user = await world.user(session)
        saved = [
            await TransactionService(session).create_from_draft(
                user, await _draft(world, session, user)
            )
            for _ in range(3)
        ]
        await session.commit()
    last = saved[-1].id

    async def undo(session: AsyncSession, actor: User) -> None:
        await TransactionService(session).undo(actor, last)

    assert await world.overlap((user.id, undo), (user.id, undo)) == ["ok", "UndoExpiredError"]
    async with world.session() as session:
        hits = await session.scalar(select(SpaceHint.hits).where(SpaceHint.user_id == user.id))
        assert hits == 2


async def test_double_tap_makes_one_recurring_rule(world: World) -> None:
    async with world.session() as session:
        user = await world.user(session)
        saved = await TransactionService(session).create_from_draft(
            user, await _draft(world, session, user)
        )
        await session.commit()

    async def repeat(session: AsyncSession, actor: User) -> None:
        await RecurringService(session).create_from_transaction(
            actor, saved.id, RecurringFrequency.MONTHLY, 5
        )

    assert await world.overlap((user.id, repeat), (user.id, repeat)) == ["ok", "ok"]
    assert await _count(world, RecurringRule, RecurringRule.created_by == user.id) == 1


async def _team(w: World, session: AsyncSession, **roles: Role) -> tuple[Space, User, list[User]]:
    owner = await w.user(session, "Owner")
    space = await SpaceService(session).create(owner, name="Uy", space_type=SpaceType.TEAM)
    members = []
    for name, role in roles.items():
        member = await w.user(session, name)
        session.add(Membership(space_id=space.id, user_id=member.id, role=role))
        members.append(member)
    await session.commit()
    return space, owner, members


async def test_concurrent_transfers_leave_one_owner(world: World) -> None:
    async with world.session() as session:
        space, owner, (a, b) = await _team(world, session, a=Role.ADMIN, b=Role.MEMBER)

    def transfer_to(target: User) -> Action:
        async def action(session: AsyncSession, actor: User) -> None:
            await SpaceService(session).transfer_ownership(actor, space.id, target.id)

        return action

    results = await world.overlap((owner.id, transfer_to(a)), (owner.id, transfer_to(b)))
    assert results == ["ok", PermissionDeniedError.__name__]
    owners = Membership.role == Role.OWNER
    assert await _count(world, Membership, Membership.space_id == space.id, owners) == 1


async def test_role_change_uses_the_actors_current_role(world: World) -> None:
    """An admin who is being demoted can't use the old role for one more change."""
    async with world.session() as session:
        space, owner, (admin, member) = await _team(
            world, session, admin=Role.ADMIN, member=Role.MEMBER
        )

    async def demote(session: AsyncSession, actor: User) -> None:
        await SpaceService(session).change_role(actor, space.id, admin.id, Role.VIEWER)

    async def promote(session: AsyncSession, actor: User) -> None:
        await SpaceService(session).change_role(actor, space.id, member.id, Role.ADMIN)

    results = await world.overlap((owner.id, demote), (admin.id, promote))
    assert results[0] == "ok"
    assert results[1] in {PermissionDeniedError.__name__, MemberNotManageableError.__name__}
