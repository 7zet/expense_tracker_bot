from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert

from app.models import Budget, BudgetAlert
from app.repositories.base import Repository


class BudgetRepository(Repository):
    async def get(self, budget_id: int) -> Budget | None:
        return await self.session.get(Budget, budget_id)

    async def list_for_space(self, space_id: int, *, lock: bool = False) -> Sequence[Budget]:
        """The space-wide budget first, then category budgets by id. `lock=True` row-locks them
        until the transaction ends (serializes threshold checks of concurrent saves)."""
        stmt = (
            select(Budget)
            .where(Budget.space_id == space_id)
            .order_by(Budget.category_id.is_not(None), Budget.id)
            .execution_options(populate_existing=True)
        )
        if lock:
            stmt = stmt.with_for_update()
        return (await self.session.scalars(stmt)).all()

    async def upsert(
        self, space_id: int, category_id: int | None, limit_minor: int, currency: str
    ) -> tuple[Budget, int | None]:
        """Create or update the budget; returns (budget, previous limit or None if new).

        Race-safe: concurrent "set" taps hit the partial unique indexes and update instead.
        """
        previous = (
            await self.session.scalars(
                select(Budget.limit_minor).where(
                    Budget.space_id == space_id,
                    Budget.category_id.is_(None)
                    if category_id is None
                    else Budget.category_id == category_id,
                )
            )
        ).first()
        stmt = insert(Budget).values(
            space_id=space_id, category_id=category_id, limit_minor=limit_minor, currency=currency
        )
        if category_id is None:
            stmt = stmt.on_conflict_do_update(
                index_elements=[Budget.space_id],
                index_where=text("category_id IS NULL"),
                set_={"limit_minor": limit_minor, "currency": currency, "updated_at": func.now()},
            )
        else:
            stmt = stmt.on_conflict_do_update(
                index_elements=[Budget.space_id, Budget.category_id],
                index_where=text("category_id IS NOT NULL"),
                set_={"limit_minor": limit_minor, "currency": currency, "updated_at": func.now()},
            )
        budget_id = (await self.session.execute(stmt.returning(Budget.id))).scalar_one()
        budget = await self.session.get(Budget, budget_id, populate_existing=True)
        if budget is None:  # pragma: no cover - the row was just written
            raise RuntimeError("budget vanished after upsert")
        return budget, previous

    async def delete(self, budget: Budget) -> None:
        await self.session.execute(delete(Budget).where(Budget.id == budget.id))
        self.session.expunge(budget)

    async def delete_for_space(self, space_id: int) -> int:
        result = await self.session.execute(
            delete(Budget)
            .where(Budget.space_id == space_id)
            .execution_options(synchronize_session=False)
        )
        return int(result.rowcount or 0)  # type: ignore[attr-defined]

    async def claim_alert(self, budget_id: int, period_start: date, threshold: int) -> bool:
        """Mark a warning as sent. True only for the first caller (idempotent under races)."""
        stmt = (
            insert(BudgetAlert)
            .values(budget_id=budget_id, period_start=period_start, threshold=threshold)
            .on_conflict_do_nothing(
                index_elements=[
                    BudgetAlert.budget_id,
                    BudgetAlert.period_start,
                    BudgetAlert.threshold,
                ]
            )
            .returning(BudgetAlert.budget_id)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none() is not None

    async def clear_alerts(self, budget_id: int, period_start: date) -> None:
        """Forget this period's warnings (the limit changed: thresholds are checked again)."""
        await self.session.execute(
            delete(BudgetAlert).where(
                BudgetAlert.budget_id == budget_id, BudgetAlert.period_start == period_start
            )
        )
