"""Report math against the real DB: totals, categories, merchants, delta, time zone."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.schemas import ParsedTransaction
from app.domain.enums import Role, Source, SpaceType, TransactionKind
from app.domain.periods import Period
from app.models import Membership, User
from app.services import ReportService, SpaceService, TransactionService
from app.services.errors import NotFoundError
from tests.integration.factories import make_onboarded_user, make_user
from tests.integration.test_drafts_transactions import Clock, category_named

pytestmark = pytest.mark.integration

# Thursday 10 Dec 2026, 15:00 in Tashkent (UTC+5)
NOW = datetime(2026, 12, 10, 10, 0, tzinfo=UTC)


async def save(
    session: AsyncSession,
    user: User,
    *,
    amount: str,
    at: datetime,
    merchant: str | None = None,
    currency: str = "UZS",
    kind: TransactionKind = TransactionKind.EXPENSE,
    category: str | None = None,
    space_id: int | None = None,
) -> None:
    space = space_id or user.active_space_id or 0
    category_id = await category_named(session, space, category) if category else None
    service = TransactionService(session, clock=Clock(NOW))
    view = await service.drafts.create(
        user,
        ParsedTransaction(
            kind=kind,
            amount=Decimal(amount),
            currency=currency,
            merchant=merchant,
            occurred_at=at,
            category_id=category_id,
        ),
        space_id=space,
        source=Source.TEXT,
    )
    await service.create_from_draft(user, view.id)


async def test_today_report(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    today = NOW - timedelta(hours=2)
    await save(
        db_session, user, amount="45000", at=today, merchant="Evos", category="Cafes & restaurants"
    )
    await save(
        db_session, user, amount="30000", at=today, merchant="EVOS", category="Cafes & restaurants"
    )
    await save(
        db_session, user, amount="25000", at=today, merchant="Yandex Go", category="Transport"
    )
    await save(db_session, user, amount="5000", at=today)  # no category, no merchant
    await save(db_session, user, amount="3", at=today, currency="USD", merchant="Starbucks")
    await save(
        db_session, user, amount="8000000", at=today, kind=TransactionKind.INCOME, category="Salary"
    )
    # yesterday before 15:00 → previous period; yesterday after 15:00 → excluded
    await save(db_session, user, amount="50000", at=NOW - timedelta(days=1, hours=1))
    await save(db_session, user, amount="999000", at=NOW - timedelta(days=1) + timedelta(hours=1))
    # a deleted record does not count
    await save(db_session, user, amount="777000", at=today, merchant="Deleted")
    recent = await TransactionService(db_session).list_recent(user, user.active_space_id or 0, 1)
    await TransactionService(db_session).delete(user, recent[0].id)

    report = await ReportService(db_session, clock=Clock(NOW)).build(user, Period.TODAY)

    assert report.expense_minor == (45000 + 30000 + 25000 + 5000) * 100
    assert report.income_minor == 8_000_000 * 100
    assert report.previous_expense_minor == 50000 * 100
    assert report.expense_delta_pct == Decimal("110.0")
    assert report.income_delta_pct is None
    assert report.pending_fx == 1
    assert report.count == 5
    names = [
        (line.category.name_en if line.category else None, line.total_minor)
        for line in report.expenses
    ]
    assert names == [
        ("Cafes & restaurants", 7_500_000),
        ("Transport", 2_500_000),
        (None, 500_000),
    ]
    assert [(m.merchant, m.total_minor, m.count) for m in report.top_merchants] == [
        ("Evos", 7_500_000, 2),
        ("Yandex Go", 2_500_000, 1),
    ]
    assert report.incomes[0].category is not None
    assert report.incomes[0].category.name_en == "Salary"


async def test_week_and_month_boundaries_in_user_timezone(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    monday_local_midnight = datetime(2026, 12, 6, 19, 0, tzinfo=UTC)  # Mon 7 Dec 00:00 Tashkent
    await save(db_session, user, amount="1000", at=monday_local_midnight)
    # Sunday 23:59: not this week, and after "Mon 00:00 – Thu 15:00" of last week
    await save(db_session, user, amount="2000", at=monday_local_midnight - timedelta(minutes=1))
    await save(
        db_session, user, amount="16000", at=monday_local_midnight - timedelta(days=7, hours=-1)
    )
    await save(db_session, user, amount="4000", at=datetime(2026, 11, 3, tzinfo=UTC))
    await save(db_session, user, amount="8000", at=datetime(2026, 11, 20, tzinfo=UTC))

    service = ReportService(db_session, clock=Clock(NOW))
    week = await service.build(user, Period.WEEK)
    assert week.expense_minor == 100_000
    assert week.previous_expense_minor == 1_600_000  # same elapsed span of last week only
    assert week.expense_delta_pct == Decimal("-93.8")

    month = await service.build(user, Period.MONTH)
    assert month.expense_minor == 300_000
    assert month.previous_expense_minor == 400_000  # 1–10 Nov only (not the 20th)


async def test_empty_report_and_permissions(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    report = await ReportService(db_session, clock=Clock(NOW)).build(user, Period.MONTH)
    assert report.is_empty
    assert report.currency == "UZS"

    outsider = await make_onboarded_user(db_session)
    with pytest.raises(NotFoundError):
        await ReportService(db_session).build(outsider, Period.TODAY, space_id=user.active_space_id)
    newcomer = await make_user(db_session)
    with pytest.raises(NotFoundError):
        await ReportService(db_session).build(newcomer, Period.TODAY)


async def test_viewer_can_read_team_report(db_session: AsyncSession) -> None:
    owner = await make_onboarded_user(db_session)
    viewer = await make_onboarded_user(db_session)
    team = await SpaceService(db_session).create(owner, name="Uy", space_type=SpaceType.TEAM)
    db_session.add(Membership(space_id=team.id, user_id=viewer.id, role=Role.VIEWER))
    await db_session.flush()
    await save(db_session, owner, amount="10000", at=NOW - timedelta(hours=1), space_id=team.id)
    report = await ReportService(db_session, clock=Clock(NOW)).build(
        viewer, Period.TODAY, space_id=team.id
    )
    assert report.expense_minor == 1_000_000
