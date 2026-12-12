"""Period reports for a space: totals by category, top merchants, delta vs previous period.

All sums are in the space's base currency. Transactions still waiting for an FX rate are left
out of the sums and counted separately, so the totals never mix currencies.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Final
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import SpaceType, TransactionKind
from app.domain.periods import (
    Period,
    PeriodRange,
    current_and_previous,
    day_range,
    days_between,
    percent_change,
    preceding_range,
)
from app.domain.permissions import Action, ensure_allowed
from app.models import Category, Space, User
from app.repositories import (
    CategoryRepository,
    CategoryTotal,
    MerchantTotal,
    TransactionRepository,
    UserRepository,
)
from app.services.budgets import BudgetProgress, BudgetService
from app.services.drafts import Clock, user_tz, utcnow
from app.services.errors import InvalidInputError, NotFoundError
from app.services.spaces import SpaceService

TOP_MERCHANTS: Final = 5


@dataclass(frozen=True, slots=True)
class CategoryLine:
    category: Category | None
    total_minor: int
    count: int


@dataclass(frozen=True, slots=True)
class MemberLine:
    user: User | None  # None: deleted accounts (their records stay, anonymized)
    total_minor: int
    count: int


@dataclass(frozen=True, slots=True)
class DayLine:
    day: date
    expense_minor: int
    income_minor: int


@dataclass(frozen=True, slots=True)
class Report:
    period: Period | None  # None: a custom date range (Mini App)
    space: Space
    current: PeriodRange
    previous: PeriodRange
    expense_minor: int
    income_minor: int
    previous_expense_minor: int
    previous_income_minor: int
    expenses: list[CategoryLine] = field(default_factory=list)
    incomes: list[CategoryLine] = field(default_factory=list)
    top_merchants: list[MerchantTotal] = field(default_factory=list)
    pending_fx: int = 0
    count: int = 0
    # Expenses per member who added them — shared spaces only.
    by_member: list[MemberLine] = field(default_factory=list)
    # Progress of the space's budgets in the *current calendar month*, whatever the period.
    budgets: list[BudgetProgress] = field(default_factory=list)

    @property
    def currency(self) -> str:
        return self.space.base_currency

    @property
    def expense_delta_pct(self) -> Decimal | None:
        return percent_change(self.expense_minor, self.previous_expense_minor)

    @property
    def income_delta_pct(self) -> Decimal | None:
        return percent_change(self.income_minor, self.previous_income_minor)

    @property
    def is_empty(self) -> bool:
        return self.count == 0 and self.pending_fx == 0


def summarize(totals: list[CategoryTotal], kind: TransactionKind) -> int:
    return sum(t.total_minor for t in totals if t.kind is kind)


def category_lines(
    totals: list[CategoryTotal], kind: TransactionKind, categories: dict[int, Category]
) -> list[CategoryLine]:
    lines = [
        CategoryLine(
            categories.get(t.category_id) if t.category_id else None, t.total_minor, t.count
        )
        for t in totals
        if t.kind is kind
    ]
    return sorted(lines, key=lambda line: (-line.total_minor, line.category is None))


class ReportService:
    def __init__(self, session: AsyncSession, *, clock: Clock = utcnow) -> None:
        self.transactions = TransactionRepository(session)
        self.categories = CategoryRepository(session)
        self.users = UserRepository(session)
        self.spaces = SpaceService(session)
        self.budgets = BudgetService(session, clock=clock)
        self.clock = clock

    async def member_lines(self, space: Space, start: datetime, end: datetime) -> list[MemberLine]:
        """Expenses per member who added them; empty for personal spaces."""
        if space.type is SpaceType.PERSONAL:
            return []
        totals = await self.transactions.totals_by_member(space.id, start, end)
        known = [t.user_id for t in totals if t.user_id is not None]
        users = {u.id: u for u in await self.users.list_by_ids(known)}
        return [
            MemberLine(
                users.get(t.user_id) if t.user_id is not None else None, t.total_minor, t.count
            )
            for t in totals
        ]

    async def _space(self, user: User, space_id: int | None) -> Space:
        target = space_id or user.active_space_id
        if target is None:
            raise NotFoundError("no active space")
        space, role = await self.spaces.get_for_member(user, target)
        ensure_allowed(role, Action.VIEW_SPACE, space.type)
        return space

    async def build(self, user: User, period: Period, *, space_id: int | None = None) -> Report:
        """Report for `space_id` (default: the active space), in the user's time zone."""
        space = await self._space(user, space_id)
        now_local = self.clock().astimezone(user_tz(user))
        current, previous = current_and_previous(period, now_local)
        return await self._compose(space, period, current, previous)

    async def build_range(
        self, user: User, first: date, last: date, *, space_id: int | None = None
    ) -> Report:
        """Report for local days `first`..`last` (inclusive), compared with the span of the
        same length right before it."""
        space = await self._space(user, space_id)
        try:
            current = day_range(first, last, user_tz(user))
            previous = preceding_range(current)
        except (ValueError, OverflowError) as exc:
            raise InvalidInputError("date range") from exc
        return await self._compose(space, None, current, previous)

    async def daily(self, report: Report, tz: ZoneInfo) -> list[DayLine]:
        """Expense/income per local day of the report's range (days without records = 0)."""
        totals = await self.transactions.daily_totals(
            report.space.id, report.current.start, report.current.end, str(tz)
        )
        expense: dict[date, int] = {}
        income: dict[date, int] = {}
        for t in totals:
            target = expense if t.kind is TransactionKind.EXPENSE else income
            target[t.day] = target.get(t.day, 0) + t.total_minor
        return [
            DayLine(day, expense.get(day, 0), income.get(day, 0))
            for day in days_between(report.current.start, report.current.end, tz)
        ]

    async def _compose(
        self, space: Space, period: Period | None, current: PeriodRange, previous: PeriodRange
    ) -> Report:
        totals = await self.transactions.totals_by_category(space.id, current.start, current.end)
        prev_totals = await self.transactions.totals_by_category(
            space.id, previous.start, previous.end
        )
        categories = {
            c.id: c for c in await self.categories.list_for_space(space.id, include_archived=True)
        }
        return Report(
            period=period,
            space=space,
            current=current,
            previous=previous,
            expense_minor=summarize(totals, TransactionKind.EXPENSE),
            income_minor=summarize(totals, TransactionKind.INCOME),
            previous_expense_minor=summarize(prev_totals, TransactionKind.EXPENSE),
            previous_income_minor=summarize(prev_totals, TransactionKind.INCOME),
            expenses=category_lines(totals, TransactionKind.EXPENSE, categories),
            incomes=category_lines(totals, TransactionKind.INCOME, categories),
            top_merchants=await self.transactions.top_merchants(
                space.id, current.start, current.end, TOP_MERCHANTS
            ),
            pending_fx=await self.transactions.count_pending_fx(
                space.id, current.start, current.end
            ),
            count=sum(t.count for t in totals),
            by_member=await self.member_lines(space, current.start, current.end),
            budgets=(await self.budgets.progress_for_space(space))[0],
        )
