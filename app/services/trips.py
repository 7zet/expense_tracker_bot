"""Trip spaces: auto-archive after `ends_at` and an end-of-trip summary (CLAUDE.md §2.1)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import TransactionKind
from app.models import Space, User
from app.repositories import (
    CategoryRepository,
    SpaceRepository,
    TransactionRepository,
    UserRepository,
)
from app.services.drafts import Clock, utcnow
from app.services.reports import CategoryLine, MemberLine, ReportService, category_lines, summarize
from app.services.spaces import SpaceService

# The whole life of a space (records can be back-dated before `starts_at`).
ALL_TIME_START: Final = datetime(2000, 1, 1, tzinfo=UTC)
ALL_TIME_END: Final = datetime(2200, 1, 1, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class TripSummary:
    space: Space
    members: list[User]  # everyone who gets the summary
    expense_minor: int
    income_minor: int
    expenses: list[CategoryLine] = field(default_factory=list)
    by_member: list[MemberLine] = field(default_factory=list)
    pending_fx: int = 0
    count: int = 0

    @property
    def currency(self) -> str:
        return self.space.base_currency


class TripService:
    def __init__(self, session: AsyncSession, *, clock: Clock = utcnow) -> None:
        self.session = session
        self.spaces_repo = SpaceRepository(session)
        self.spaces = SpaceService(session)
        self.transactions = TransactionRepository(session)
        self.categories = CategoryRepository(session)
        self.users = UserRepository(session)
        self.reports = ReportService(session, clock=clock)
        self.clock = clock

    async def summarize(self, space: Space) -> TripSummary:
        totals = await self.transactions.totals_by_category(space.id, ALL_TIME_START, ALL_TIME_END)
        categories = {
            c.id: c for c in await self.categories.list_for_space(space.id, include_archived=True)
        }
        return TripSummary(
            space=space,
            members=await self.spaces.all_members(space.id),
            expense_minor=summarize(totals, TransactionKind.EXPENSE),
            income_minor=summarize(totals, TransactionKind.INCOME),
            expenses=category_lines(totals, TransactionKind.EXPENSE, categories),
            by_member=await self.reports.member_lines(space, ALL_TIME_START, ALL_TIME_END),
            pending_fx=await self.transactions.count_pending_fx(
                space.id, ALL_TIME_START, ALL_TIME_END
            ),
            count=sum(t.count for t in totals),
        )

    async def archive_finished(self) -> list[TripSummary]:
        """Archive every trip whose end has passed; one summary per newly archived trip.

        Idempotent: a trip is claimed (archived) by exactly one run, so its summary is built
        — and sent by the caller after commit — once. Members whose active space it was fall
        back to their personal space, as with a manual archive.
        """
        summaries = []
        for space in await self.spaces_repo.claim_finished_trips(self.clock()):
            await self.spaces.users.reset_active_space_to_personal(space.id)
            summaries.append(await self.summarize(space))
        await self.session.flush()
        return summaries
