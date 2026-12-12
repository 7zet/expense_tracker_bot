"""Monthly budgets per space and per category; 80 % / 100 % warnings (CLAUDE.md §2.6).

- Periods are calendar months in DEFAULT_TIMEZONE (Asia/Tashkent): a shared space has one month
  boundary for every member.
- Spending = expenses in the space's base currency. Records still waiting for an FX rate are
  not counted (reported separately), exactly like in the reports.
- A warning is sent once per budget, month and threshold: the `budget_alerts` primary key is the
  idempotency guard (`INSERT … ON CONFLICT DO NOTHING RETURNING`), so two concurrent saves can't
  both send it. Changing a limit forgets the current month's markers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Final
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.domain.budgets import month_range, month_start, reached_thresholds, used_percent
from app.domain.enums import TransactionKind
from app.domain.money import to_minor
from app.domain.periods import PeriodRange
from app.domain.permissions import Action, ensure_allowed, is_allowed
from app.models import Budget, Category, Space, User
from app.repositories import BudgetRepository, CategoryRepository, TransactionRepository
from app.services.drafts import Clock, parse_amount_input, utcnow
from app.services.errors import InvalidInputError, NotFoundError, SpaceArchivedError
from app.services.spaces import SpaceService
from app.services.transactions import TransactionView

# Far above any real budget, far below the BIGINT range.
MAX_LIMIT: Final = Decimal("1e15")


def budget_timezone() -> ZoneInfo:
    return ZoneInfo(get_settings().default_timezone)


@dataclass(frozen=True, slots=True)
class BudgetProgress:
    budget: Budget
    category: Category | None  # None: the space-wide budget
    spent_minor: int

    @property
    def limit_minor(self) -> int:
        return self.budget.limit_minor

    @property
    def currency(self) -> str:
        return self.budget.currency

    @property
    def percent(self) -> Decimal:
        return used_percent(self.spent_minor, self.limit_minor)

    @property
    def remaining_minor(self) -> int:
        return self.limit_minor - self.spent_minor


@dataclass(frozen=True, slots=True)
class BudgetOverview:
    space: Space
    period: PeriodRange
    items: list[BudgetProgress] = field(default_factory=list)
    pending_fx: int = 0  # expenses of the month still waiting for a rate (not counted)
    can_manage: bool = False

    @property
    def total(self) -> BudgetProgress | None:
        return next((i for i in self.items if i.category is None), None)

    @property
    def by_category(self) -> list[BudgetProgress]:
        return [i for i in self.items if i.category is not None]


@dataclass(frozen=True, slots=True)
class BudgetWarning:
    """A threshold just crossed; send it (after commit) to `recipients`."""

    space: Space
    progress: BudgetProgress
    threshold: int
    recipients: list[User]


class BudgetService:
    def __init__(
        self, session: AsyncSession, *, clock: Clock = utcnow, tz: ZoneInfo | None = None
    ) -> None:
        self.session = session
        self.budgets = BudgetRepository(session)
        self.categories = CategoryRepository(session)
        self.transactions = TransactionRepository(session)
        self.spaces = SpaceService(session)
        self.clock = clock
        self.tz = tz or budget_timezone()

    def current_month(self) -> PeriodRange:
        return month_range(self.clock().astimezone(self.tz).date(), self.tz)

    # ------------------------------------------------------------------ read
    async def progress_for_space(self, space: Space) -> tuple[list[BudgetProgress], int]:
        """Progress of every budget of the space this month (no permission check: callers
        already checked that the user may view the space) + the pending-FX count."""
        budgets = [
            b
            for b in await self.budgets.list_for_space(space.id)
            if b.currency == space.base_currency
        ]
        if not budgets:
            return [], 0
        period = self.current_month()
        return (
            await self._progress(space, budgets, period),
            await self.transactions.count_pending_fx(space.id, period.start, period.end),
        )

    async def _progress(
        self, space: Space, budgets: list[Budget], period: PeriodRange
    ) -> list[BudgetProgress]:
        totals = await self.transactions.totals_by_category(space.id, period.start, period.end)
        expenses = [t for t in totals if t.kind is TransactionKind.EXPENSE]
        by_category: dict[int | None, int] = {}
        for t in expenses:
            by_category[t.category_id] = by_category.get(t.category_id, 0) + t.total_minor
        total = sum(by_category.values())
        categories = {
            c.id: c for c in await self.categories.list_for_space(space.id, include_archived=True)
        }
        return [
            BudgetProgress(
                budget=b,
                category=categories.get(b.category_id) if b.category_id else None,
                spent_minor=total if b.category_id is None else by_category.get(b.category_id, 0),
            )
            for b in budgets
        ]

    async def overview(self, user: User, space_id: int | None = None) -> BudgetOverview:
        """Budgets of `space_id` (default: the active space) with this month's progress."""
        target = space_id or user.active_space_id
        if target is None:
            raise NotFoundError("no active space")
        space, role = await self.spaces.get_for_member(user, target)
        ensure_allowed(role, Action.VIEW_SPACE, space.type)
        items, pending = await self.progress_for_space(space)
        return BudgetOverview(
            space=space,
            period=self.current_month(),
            items=items,
            pending_fx=pending,
            can_manage=is_allowed(role, Action.MANAGE_BUDGETS, space.type)
            and not space.is_archived,
        )

    async def expense_categories(self, user: User, space_id: int) -> list[Category]:
        """Categories a budget can be set for (active expense categories)."""
        space = await self._manageable_space(user, space_id)
        return list(await self.categories.list_for_space(space.id, kind=TransactionKind.EXPENSE))

    # ------------------------------------------------------------------ write
    async def _manageable_space(self, user: User, space_id: int) -> Space:
        space, role = await self.spaces.get_for_member(user, space_id)
        ensure_allowed(role, Action.MANAGE_BUDGETS, space.type)
        if space.is_archived:
            raise SpaceArchivedError(f"space {space_id} is archived")
        return space

    async def set_limit(
        self, user: User, space_id: int, category_id: int | None, text: str
    ) -> BudgetProgress:
        """Set (or change) a monthly limit typed in the space's base currency (admin+)."""
        space = await self._manageable_space(user, space_id)
        category: Category | None = None
        if category_id is not None:
            category = await self.categories.get(category_id)
            if (
                category is None
                or category.space_id != space.id
                or category.archived_at is not None
                or category.kind is not TransactionKind.EXPENSE
            ):
                raise NotFoundError(f"category {category_id} not in space {space.id}")
        amount, currency = parse_amount_input(text, space.base_currency)
        if currency != space.base_currency:
            raise InvalidInputError("currency")
        if amount > MAX_LIMIT:
            raise InvalidInputError("amount")
        limit_minor = to_minor(amount, currency)
        budget, previous = await self.budgets.upsert(
            space.id, category_id, limit_minor, space.base_currency
        )
        if previous is not None and previous != limit_minor:
            await self.budgets.clear_alerts(budget.id, self._period_key(self.current_month()))
        await self.session.flush()
        progress = await self._progress(space, [budget], self.current_month())
        return progress[0]

    async def remove(self, user: User, budget_id: int) -> Budget:
        budget = await self.budgets.get(budget_id)
        if budget is None:
            raise NotFoundError(f"budget {budget_id} not found")
        await self._manageable_space(user, budget.space_id)
        await self.budgets.delete(budget)
        await self.session.flush()
        return budget

    # ------------------------------------------------------------------ warnings
    def _period_key(self, period: PeriodRange) -> date:
        return month_start(period.start.astimezone(self.tz).date())

    async def check_after_save(self, saved: TransactionView, actor: User) -> list[BudgetWarning]:
        """Thresholds newly reached by this saved record. Call inside the saving transaction;
        send the warnings after commit (best effort).

        The budget rows are locked first: of two concurrent saves the second waits for the
        first to commit and then sums both records, so a threshold crossed only by the two
        together is not missed."""
        t, space = saved.transaction, saved.space
        if (
            t.kind is not TransactionKind.EXPENSE
            or t.base_amount_minor is None
            or t.deleted_at is not None
            or space.is_archived
        ):
            return []
        period = self.current_month()
        if not period.start <= t.occurred_at < period.end:
            return []  # back-dated into an earlier month: that month is over
        budgets = [
            b
            for b in await self.budgets.list_for_space(space.id, lock=True)
            if b.currency == space.base_currency
            and (b.category_id is None or b.category_id == t.category_id)
        ]
        if not budgets:
            return []
        key = self._period_key(period)
        warnings: list[BudgetWarning] = []
        recipients: list[User] | None = None
        for progress in await self._progress(space, budgets, period):
            newly = [
                threshold
                for threshold in reached_thresholds(progress.spent_minor, progress.limit_minor)
                if await self.budgets.claim_alert(progress.budget.id, key, threshold)
            ]
            if not newly:
                continue
            if recipients is None:
                recipients = await self.spaces.budget_recipients(space, actor)
            warnings.append(BudgetWarning(space, progress, max(newly), recipients))
        await self.session.flush()
        return warnings
