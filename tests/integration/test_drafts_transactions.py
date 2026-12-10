"""Draft → transaction flow, undo window, permissions, hints, expiry (real Postgres)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.fake import FakeProvider
from app.ai.parser import AIParser, ParseStatus
from app.ai.schemas import FieldConfidence, LLMTransaction, ParsedTransaction
from app.domain.enums import DraftStatus, Role, Source, SpaceType, TransactionKind
from app.domain.permissions import PermissionDeniedError
from app.models import Membership, RawInput, SpaceHint, Transaction, User
from app.services import (
    CategoryService,
    DraftService,
    SpaceService,
    TextInputService,
    TransactionService,
)
from app.services.errors import (
    DraftClosedError,
    DraftExpiredError,
    InvalidInputError,
    NotFoundError,
    NoWritableSpaceError,
    UndoExpiredError,
)
from tests.integration.factories import make_onboarded_user, make_user

pytestmark = pytest.mark.integration


class Clock:
    def __init__(self, now: datetime | None = None) -> None:
        self.now = now or datetime.now(UTC)

    def __call__(self) -> datetime:
        return self.now


def parsed(**overrides: object) -> ParsedTransaction:
    data: dict[str, object] = {
        "kind": TransactionKind.EXPENSE,
        "amount": Decimal("45000"),
        "currency": "UZS",
        "merchant": "Evos",
    }
    data.update(overrides)
    return ParsedTransaction.model_validate(data)


async def category_named(session: AsyncSession, space_id: int, name_en: str) -> int:
    for category in await CategoryService(session).list_for_space(space_id):
        if category.name_en == name_en:
            return category.id
    raise AssertionError(name_en)


async def add_member(session: AsyncSession, space_id: int, user: User, role: Role) -> None:
    session.add(Membership(space_id=space_id, user_id=user.id, role=role))
    await session.flush()


# ------------------------------------------------------------------------- drafts
async def test_create_save_draft_same_currency(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    space_id = user.active_space_id
    assert space_id is not None
    cafe = await category_named(db_session, space_id, "Cafes & restaurants")
    drafts = DraftService(db_session)

    view = await drafts.create(
        user, parsed(category_id=cafe), space_id=space_id, source=Source.TEXT
    )
    assert view.draft.status is DraftStatus.PENDING
    assert view.payload.amount == Decimal("45000.00")
    assert view.category is not None
    assert view.category.id == cafe
    assert view.draft.expires_at - datetime.now(UTC) > timedelta(hours=23)

    saved = await TransactionService(db_session).create_from_draft(user, view.id)
    tx = saved.transaction
    assert tx.amount_minor == 4_500_000
    assert tx.base_amount_minor == 4_500_000
    assert tx.fx_rate == Decimal(1)
    assert tx.fx_source == "same_currency"
    assert tx.merchant_normalized == "evos"
    assert tx.category_id == cafe
    assert tx.created_by == user.id
    assert not saved.rate_pending
    assert view.draft.status == DraftStatus.SAVED  # type: ignore[comparison-overlap]
    assert view.draft.transaction_id == tx.id

    with pytest.raises(DraftClosedError):
        await TransactionService(db_session).create_from_draft(user, view.id)


async def test_foreign_currency_is_rate_pending(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    view = await DraftService(db_session).create(
        user,
        parsed(amount=Decimal("3.5"), currency="USD"),
        space_id=user.active_space_id or 0,
        source=Source.TEXT,
    )
    saved = await TransactionService(db_session).create_from_draft(user, view.id)
    tx = saved.transaction
    assert (tx.amount_minor, tx.currency) == (350, "USD")
    assert tx.base_amount_minor is None
    assert tx.fx_rate is None
    assert tx.fx_date is None
    assert tx.fx_source is None
    assert saved.rate_pending


async def test_other_users_draft_is_not_found(db_session: AsyncSession) -> None:
    owner = await make_onboarded_user(db_session)
    stranger = await make_onboarded_user(db_session)
    view = await DraftService(db_session).create(
        owner, parsed(), space_id=owner.active_space_id or 0, source=Source.TEXT
    )
    with pytest.raises(NotFoundError):
        await TransactionService(db_session).create_from_draft(stranger, view.id)
    with pytest.raises(NotFoundError):
        await DraftService(db_session).cancel(stranger, view.id)


async def test_cannot_draft_into_foreign_space(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    other = await make_onboarded_user(db_session)
    with pytest.raises(NotFoundError):
        await DraftService(db_session).create(
            user, parsed(), space_id=other.active_space_id or 0, source=Source.TEXT
        )


async def test_viewer_cannot_create_or_save(db_session: AsyncSession) -> None:
    owner = await make_onboarded_user(db_session)
    viewer = await make_onboarded_user(db_session)
    team = await SpaceService(db_session).create(owner, name="Uy", space_type=SpaceType.TEAM)
    await add_member(db_session, team.id, viewer, Role.VIEWER)

    with pytest.raises(PermissionDeniedError):
        await DraftService(db_session).create(
            viewer, parsed(), space_id=team.id, source=Source.TEXT
        )
    writable = await DraftService(db_session).writable_spaces(viewer)
    assert team.id not in {v.space.id for v in writable}

    # a draft in the viewer's own space can't be moved into the team space either
    view = await DraftService(db_session).create(
        viewer, parsed(), space_id=viewer.active_space_id or 0, source=Source.TEXT
    )
    with pytest.raises(PermissionDeniedError):
        await DraftService(db_session).set_space(viewer, view.id, team.id)


async def test_set_space_remaps_category_by_name(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    personal = user.active_space_id or 0
    team = await SpaceService(db_session).create(user, name="Uy", space_type=SpaceType.TEAM)
    cafe = await category_named(db_session, personal, "Cafes & restaurants")
    drafts = DraftService(db_session)
    view = await drafts.create(
        user, parsed(category_id=cafe), space_id=personal, source=Source.TEXT
    )

    moved = await drafts.set_space(user, view.id, team.id)

    assert moved.space.id == team.id
    assert moved.category is not None
    assert moved.category.space_id == team.id
    assert moved.category.name_en == "Cafes & restaurants"
    assert moved.payload.confidence.space == 1.0


async def test_set_category_and_kind(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    space = user.active_space_id or 0
    drafts = DraftService(db_session)
    view = await drafts.create(user, parsed(), space_id=space, source=Source.TEXT)
    salary = await category_named(db_session, space, "Salary")

    updated = await drafts.set_category(user, view.id, salary)
    assert updated.payload.kind is TransactionKind.INCOME
    assert updated.payload.category_id == salary

    other = await make_onboarded_user(db_session)
    foreign = await category_named(db_session, other.active_space_id or 0, "Salary")
    with pytest.raises(NotFoundError):
        await drafts.set_category(user, view.id, foreign)

    categories = await drafts.categories_for(user, view.id)
    assert categories[0].kind is TransactionKind.INCOME  # the draft's kind first


async def test_edit_amount_note_date(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    clock = Clock(datetime(2026, 12, 10, 10, 0, tzinfo=UTC))  # 15:00 in Tashkent
    drafts = DraftService(db_session, clock=clock)
    view = await drafts.create(
        user, parsed(), space_id=user.active_space_id or 0, source=Source.TEXT
    )

    view = await drafts.set_amount(user, view.id, "3.5$")
    assert (view.payload.amount, view.payload.currency) == (Decimal("3.50"), "USD")
    view = await drafts.set_amount(user, view.id, "25k")
    assert (view.payload.amount, view.payload.currency) == (Decimal("25000.00"), "USD")
    with pytest.raises(InvalidInputError):
        await drafts.set_amount(user, view.id, "lots")

    view = await drafts.set_note(user, view.id, "  tushlik   ofisda ")
    assert view.payload.note == "tushlik ofisda"
    view = await drafts.set_note(user, view.id, "-")
    assert view.payload.note is None

    view = await drafts.set_date(user, view.id, "kecha")
    assert view.payload.occurred_at == datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
    with pytest.raises(InvalidInputError):
        await drafts.set_date(user, view.id, "31.31")


async def test_cancel_and_expiry(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    clock = Clock()
    drafts = DraftService(db_session, clock=clock)
    space = user.active_space_id or 0

    cancelled = await drafts.create(user, parsed(), space_id=space, source=Source.TEXT)
    await drafts.cancel(user, cancelled.id)
    assert cancelled.draft.status is DraftStatus.CANCELLED
    with pytest.raises(DraftClosedError):
        await drafts.set_note(user, cancelled.id, "x")

    stale = await drafts.create(user, parsed(), space_id=space, source=Source.TEXT)
    fresh = await drafts.create(user, parsed(), space_id=space, source=Source.TEXT)
    clock.now += timedelta(hours=25)
    fresh.draft.expires_at = clock.now + timedelta(hours=1)
    await db_session.flush()

    assert await drafts.expire_stale() == 1
    await db_session.refresh(stale.draft)
    assert stale.draft.status is DraftStatus.EXPIRED
    with pytest.raises(DraftExpiredError):
        await TransactionService(db_session, clock=clock).create_from_draft(user, stale.id)
    assert (await drafts.get_pending_view(user, fresh.id)).id == fresh.id


async def test_lazy_expiry_on_access(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    clock = Clock()
    drafts = DraftService(db_session, clock=clock)
    view = await drafts.create(
        user, parsed(), space_id=user.active_space_id or 0, source=Source.TEXT
    )
    clock.now += timedelta(hours=24, seconds=1)
    with pytest.raises(DraftExpiredError):
        await drafts.set_note(user, view.id, "x")
    assert view.draft.status is DraftStatus.EXPIRED


# ------------------------------------------------------------------------- undo / delete
async def test_undo_within_window_reopens_draft(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    clock = Clock()
    service = TransactionService(db_session, clock=clock)
    view = await service.drafts.create(
        user, parsed(), space_id=user.active_space_id or 0, source=Source.TEXT
    )
    saved = await service.create_from_draft(user, view.id)
    clock.now = saved.transaction.created_at + timedelta(minutes=9, seconds=59)

    draft = await service.undo(user, saved.id)

    assert saved.transaction.deleted_at is not None
    assert draft is not None
    assert draft.status is DraftStatus.PENDING
    assert draft.transaction_id is None
    hints = (await db_session.scalars(select(SpaceHint).where(SpaceHint.user_id == user.id))).all()
    assert hints == []  # the undone save taught nothing
    # ...and the draft can be saved again
    again = await service.create_from_draft(user, view.id)
    assert again.id != saved.id
    with pytest.raises(UndoExpiredError):
        await service.undo(user, saved.id)  # already undone


async def test_undo_after_window_fails(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    clock = Clock()
    service = TransactionService(db_session, clock=clock)
    view = await service.drafts.create(
        user, parsed(), space_id=user.active_space_id or 0, source=Source.TEXT
    )
    saved = await service.create_from_draft(user, view.id)
    clock.now = saved.transaction.created_at + timedelta(minutes=10, seconds=1)
    with pytest.raises(UndoExpiredError):
        await service.undo(user, saved.id)
    assert saved.transaction.deleted_at is None

    stranger = await make_onboarded_user(db_session)
    with pytest.raises(NotFoundError):
        await service.undo(stranger, saved.id)


async def test_delete_permissions(db_session: AsyncSession) -> None:
    owner = await make_onboarded_user(db_session)
    member = await make_onboarded_user(db_session)
    other_member = await make_onboarded_user(db_session)
    team = await SpaceService(db_session).create(owner, name="Uy", space_type=SpaceType.TEAM)
    await add_member(db_session, team.id, member, Role.MEMBER)
    await add_member(db_session, team.id, other_member, Role.MEMBER)
    service = TransactionService(db_session)

    view = await service.drafts.create(member, parsed(), space_id=team.id, source=Source.TEXT)
    saved = await service.create_from_draft(member, view.id)

    with pytest.raises(PermissionDeniedError):
        await service.delete(other_member, saved.id)  # member can't delete others' records
    with pytest.raises(PermissionDeniedError):
        await service.set_note(other_member, saved.id, "hack")
    await service.delete(owner, saved.id)  # owner can
    assert saved.transaction.deleted_at is not None
    assert await service.list_recent(member, team.id) == []
    with pytest.raises(NotFoundError):
        await service.get(member, saved.id)


async def test_edit_saved_transaction(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    service = TransactionService(db_session)
    view = await service.drafts.create(
        user, parsed(), space_id=user.active_space_id or 0, source=Source.TEXT
    )
    saved = await service.create_from_draft(user, view.id)

    edited = await service.set_amount(user, saved.id, "10$")
    assert (edited.transaction.amount_minor, edited.transaction.currency) == (1000, "USD")
    assert edited.rate_pending
    edited = await service.set_amount(user, saved.id, "50 ming so'm")
    assert edited.transaction.base_amount_minor == 5_000_000
    edited = await service.set_note(user, saved.id, "lunch")
    assert edited.transaction.note == "lunch"
    groceries = await category_named(db_session, user.active_space_id or 0, "Groceries")
    edited = await service.set_category(user, saved.id, groceries)
    assert edited.category is not None
    assert edited.category.id == groceries
    edited = await service.set_date(user, saved.id, "bugun")
    assert edited.transaction.occurred_at <= datetime.now(UTC)


async def test_list_recent_order_and_limit(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    service = TransactionService(db_session)
    base = datetime.now(UTC) - timedelta(days=1)
    for n in range(12):
        view = await service.drafts.create(
            user,
            parsed(amount=Decimal(1000 + n), occurred_at=base + timedelta(minutes=n)),
            space_id=user.active_space_id or 0,
            source=Source.TEXT,
        )
        await service.create_from_draft(user, view.id)
    recent = await service.list_recent(user, user.active_space_id or 0)
    assert len(recent) == 10
    assert recent[0].transaction.amount_minor == 101_100  # the latest first
    outsider = await make_user(db_session)
    with pytest.raises(NotFoundError):
        await service.list_recent(outsider, user.active_space_id or 0)


# ------------------------------------------------------------------------- hints
async def test_space_hints_are_learned(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    space = user.active_space_id or 0
    cafe = await category_named(db_session, space, "Cafes & restaurants")
    service = TransactionService(db_session)
    for merchant, category in (
        ("Evos", None),
        ("EVOS LLC", cafe),
        ("evos", None),
        ("Korzinka", None),
    ):
        view = await service.drafts.create(
            user,
            parsed(merchant=merchant, category_id=category),
            space_id=space,
            source=Source.TEXT,
        )
        await service.create_from_draft(user, view.id)

    rows = await service.hints.list_for_merchant(user.id, "evos")
    assert [(r.space_id, r.hits, r.category_id) for r in rows] == [(space, 3, cafe)]
    assert (await service.hints.list_for_merchant(user.id, "korzinka"))[0].hits == 1

    # no merchant → nothing to learn
    view = await service.drafts.create(
        user, parsed(merchant=None), space_id=space, source=Source.TEXT
    )
    await service.create_from_draft(user, view.id)
    count = len(
        (await db_session.scalars(select(SpaceHint).where(SpaceHint.user_id == user.id))).all()
    )
    assert count == 2


# ------------------------------------------------------------------------- text input
async def test_text_input_fast_path(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    provider = FakeProvider()
    result = await TextInputService(db_session, AIParser(provider, None)).handle(user, "taksi 25k")
    assert result.status is ParseStatus.OK
    [view] = result.drafts
    assert view.payload.amount == Decimal("25000.00")
    assert view.payload.merchant == "taksi"
    assert view.space.id == user.active_space_id
    assert provider.calls == 0
    raw = await db_session.get(RawInput, view.draft.raw_input_id)
    assert raw is not None
    assert raw.text == "taksi 25k"
    assert raw.source is Source.TEXT


async def test_text_input_without_llm(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    result = await TextInputService(db_session, AIParser(None, None)).handle(
        user, "kecha evosda qirq besh mingga ovqatlandim"
    )
    assert result.status is ParseStatus.AI_UNAVAILABLE
    assert result.drafts == []


async def test_text_input_llm_multiple_and_validation(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    team = await SpaceService(db_session).create(user, name="Uy", space_type=SpaceType.TEAM)
    stranger = await make_onboarded_user(db_session)
    team_cafe = await category_named(db_session, team.id, "Cafes & restaurants")
    provider = FakeProvider(
        [
            LLMTransaction(kind="expense", amount="20000", currency="UZS", note="taksi"),
            LLMTransaction(
                kind="expense",
                amount="50000",
                currency="UZS",
                merchant="Evos",
                space_id=team.id,
                category_id=team_cafe,
            ),
            LLMTransaction(
                kind="expense", amount="7000", currency="UZS", space_id=stranger.active_space_id
            ),
            LLMTransaction(kind="expense", amount="-1", currency="UZS"),
        ]
    )
    result = await TextInputService(db_session, AIParser(provider, None)).handle(
        user, "taksi 20k, evosda 50k (Uy), non 7k, va yana minus bir"
    )
    assert result.status is ParseStatus.OK
    assert [d.payload.amount for d in result.drafts] == [
        Decimal("20000.00"),
        Decimal("50000.00"),
        Decimal("7000.00"),
    ]
    taxi, evos, bread = result.drafts
    assert taxi.space.id == user.active_space_id
    assert (evos.space.id, evos.payload.category_id) == (team.id, team_cafe)
    assert bread.space.id == user.active_space_id  # foreign space id was dropped
    request = provider.requests[0]
    assert {s.id for s in request.spaces} == {user.active_space_id, team.id}
    assert request.spaces[0].id == user.active_space_id  # default space first


async def test_explicit_mention_wins(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    team = await SpaceService(db_session).create(user, name="Uy", space_type=SpaceType.TEAM)
    result = await TextInputService(db_session, AIParser(None, None)).handle(
        user, "non 8000 uy uchun"
    )
    [view] = result.drafts
    assert view.space.id == team.id
    assert view.payload.merchant == "non"
    assert view.payload.confidence.space == 1.0


async def test_viewer_only_user_cannot_add(db_session: AsyncSession) -> None:
    owner = await make_onboarded_user(db_session)
    viewer = await make_user(db_session)
    team = await SpaceService(db_session).create(owner, name="Uy", space_type=SpaceType.TEAM)
    await add_member(db_session, team.id, viewer, Role.VIEWER)
    viewer.active_space_id = team.id
    await db_session.flush()
    with pytest.raises(NoWritableSpaceError):
        await TextInputService(db_session, AIParser(None, None)).handle(viewer, "taksi 25k")


async def test_transaction_check_constraint(db_session: AsyncSession) -> None:
    rows = (
        await db_session.scalars(select(Transaction).where(Transaction.amount_minor <= 0))
    ).all()
    assert rows == []
    assert FieldConfidence().overall() == 1.0
