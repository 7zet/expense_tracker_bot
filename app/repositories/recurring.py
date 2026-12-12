from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import delete, select, update

from app.domain.enums import RecurringPauseReason
from app.models import RecurringRule
from app.repositories.base import Repository


class RecurringRuleRepository(Repository):
    async def get(self, rule_id: int) -> RecurringRule | None:
        return await self.session.get(RecurringRule, rule_id)

    async def add(self, rule: RecurringRule) -> RecurringRule:
        self.session.add(rule)
        await self.session.flush()
        return rule

    async def delete(self, rule: RecurringRule) -> None:
        await self.session.execute(delete(RecurringRule).where(RecurringRule.id == rule.id))
        self.session.expunge(rule)

    async def find_for_source(self, user_id: int, transaction_id: int) -> RecurringRule | None:
        stmt = select(RecurringRule).where(
            RecurringRule.created_by == user_id,
            RecurringRule.source_transaction_id == transaction_id,
        )
        return (await self.session.scalars(stmt)).first()

    async def list_for_spaces(self, space_ids: Sequence[int]) -> Sequence[RecurringRule]:
        if not space_ids:
            return []
        stmt = (
            select(RecurringRule)
            .where(RecurringRule.space_id.in_(list(space_ids)))
            .order_by(RecurringRule.active.desc(), RecurringRule.next_run_at, RecurringRule.id)
        )
        return (await self.session.scalars(stmt)).all()

    async def claim_due(self, now: datetime, limit: int) -> Sequence[RecurringRule]:
        """Active rules whose `next_run_at` has passed, row-locked until the transaction ends.

        `FOR UPDATE SKIP LOCKED`: a second worker running at the same time skips them; once the
        first one commits, `next_run_at` lies in the future, so a rule runs once per due date.
        """
        stmt = (
            select(RecurringRule)
            .where(RecurringRule.active.is_(True), RecurringRule.next_run_at <= now)
            .order_by(RecurringRule.next_run_at, RecurringRule.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        return (await self.session.scalars(stmt)).all()

    async def postpone(self, rule_id: int, until: datetime) -> None:
        await self.session.execute(
            update(RecurringRule)
            .where(RecurringRule.id == rule_id)
            .values(next_run_at=until)
            .execution_options(synchronize_session=False)
        )

    async def pause_for_member(
        self, space_id: int, user_id: int, reason: RecurringPauseReason
    ) -> int:
        """Pause the rules a user created in a space (they left or were removed)."""
        result = await self.session.execute(
            update(RecurringRule)
            .where(
                RecurringRule.space_id == space_id,
                RecurringRule.created_by == user_id,
                RecurringRule.active.is_(True),
            )
            .values(active=False, paused_reason=reason)
            .execution_options(synchronize_session=False)
        )
        return int(result.rowcount or 0)  # type: ignore[attr-defined]
