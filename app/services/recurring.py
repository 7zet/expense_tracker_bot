"""Recurring rules (rent, subscriptions): a template that becomes a *draft* on every due date.
The user still confirms every record with one tap.

Who manages a rule: its creator, and the space's owner/admins (`Action.MANAGE_RECURRING`).
A rule pauses itself (`paused_reason`) when its creator left the space, lost the right to add
records, or the space was archived; a deleted space or account removes its rules (DB cascade).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.schemas import ParsedTransaction
from app.config import get_settings
from app.domain.enums import RecurringFrequency, RecurringPauseReason, Role, Source
from app.domain.money import from_minor
from app.domain.permissions import Action, PermissionDeniedError, is_allowed
from app.domain.recurring import first_run, following_run, is_valid_day
from app.logging import get_logger
from app.models import Category, RecurringRule, Space, User
from app.repositories import (
    CategoryRepository,
    MembershipRepository,
    RecurringRuleRepository,
    SpaceRepository,
    UserRepository,
)
from app.services.drafts import Clock, DraftService, user_tz, utcnow
from app.services.errors import InvalidInputError, NotFoundError, SpaceArchivedError
from app.services.fx import FxService
from app.services.spaces import SpaceService
from app.services.transactions import TransactionService

log = get_logger(__name__)

CLAIM_BATCH: Final = 500
# A rule whose draft could not be created is tried again after this delay.
RETRY_DELAY: Final = timedelta(hours=1)


def rule_tz(rule: RecurringRule) -> ZoneInfo:
    try:
        return ZoneInfo(rule.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(get_settings().default_timezone)


@dataclass(frozen=True, slots=True)
class RuleView:
    rule: RecurringRule
    space: Space
    category: Category | None
    creator: User | None
    can_manage: bool

    @property
    def id(self) -> int:
        return self.rule.id


@dataclass(frozen=True, slots=True)
class DueDraft:
    """A draft created by the cron for `user` (its card is sent after commit)."""

    user: User
    draft_id: int
    rule_id: int


def can_manage_rule(rule: RecurringRule, user_id: int, role: Role | None) -> bool:
    return rule.created_by == user_id or is_allowed(role, Action.MANAGE_RECURRING)


class RecurringService:
    def __init__(
        self, session: AsyncSession, *, clock: Clock = utcnow, fx: FxService | None = None
    ) -> None:
        self.session = session
        self.rules = RecurringRuleRepository(session)
        self.spaces_repo = SpaceRepository(session)
        self.memberships = MembershipRepository(session)
        self.categories = CategoryRepository(session)
        self.users = UserRepository(session)
        self.spaces = SpaceService(session)
        self.transactions = TransactionService(session, clock=clock, fx=fx)
        self.drafts = DraftService(session, clock=clock, fx=fx)
        self.clock = clock

    # ------------------------------------------------------------------ create
    async def create_from_transaction(
        self, user: User, transaction_id: int, frequency: RecurringFrequency, day: int
    ) -> RuleView:
        """A rule from a saved record (amount, currency, category, merchant, note, space).

        The same user making the same record recurring again updates the existing rule.
        """
        if not is_valid_day(frequency, day):
            raise InvalidInputError("day")
        # Locked: a double tap must find the first tap's rule instead of adding a second one.
        view = await self.transactions.get(user, transaction_id, lock=True)
        space, _role = await self.drafts.writable_space(user, view.space.id)
        t = view.transaction
        tz = user_tz(user)
        rule = await self.rules.find_for_source(user.id, t.id)
        is_new = rule is None
        if rule is None:
            rule = RecurringRule(created_by=user.id, source_transaction_id=t.id)
        rule.space_id, rule.kind = space.id, t.kind
        rule.amount_minor, rule.currency = t.amount_minor, t.currency
        rule.category_id, rule.merchant, rule.note = t.category_id, t.merchant, t.note
        rule.frequency, rule.day, rule.timezone = frequency, day, str(tz)
        rule.next_run_at = first_run(frequency, day, self.clock(), tz)
        rule.active, rule.paused_reason = True, None
        if is_new:
            await self.rules.add(rule)
        await self.session.flush()
        return RuleView(rule, space, view.category, user, can_manage=True)

    # ------------------------------------------------------------------ read
    async def list_for_user(self, user: User) -> list[RuleView]:
        """Rules the user may manage, across all their spaces (archived ones included)."""
        spaces = {
            v.space.id: v for v in await self.spaces.list_for_user(user, include_archived=True)
        }
        rules = await self.rules.list_for_spaces(sorted(spaces))
        manageable = [r for r in rules if can_manage_rule(r, user.id, spaces[r.space_id].role)]
        category_ids = sorted({r.category_id for r in manageable if r.category_id})
        categories = {c.id: c for c in await self.categories.list_by_ids(category_ids)}
        creator_ids = sorted({r.created_by for r in manageable})
        creators = {u.id: u for u in await self.users.list_by_ids(creator_ids)}
        return [
            RuleView(
                r,
                spaces[r.space_id].space,
                categories.get(r.category_id or 0),
                creators.get(r.created_by),
                can_manage=True,
            )
            for r in manageable
        ]

    async def get(self, user: User, rule_id: int) -> RuleView:
        rule = await self.rules.get(rule_id)
        if rule is None:
            raise NotFoundError(f"rule {rule_id} not found")
        try:
            space, role = await self.spaces.get_for_member(user, rule.space_id)
        except NotFoundError:
            raise NotFoundError(f"rule {rule_id} not found") from None
        if not can_manage_rule(rule, user.id, role):
            raise PermissionDeniedError(role, Action.MANAGE_RECURRING, space.type)
        category = await self.categories.get(rule.category_id) if rule.category_id else None
        creator = await self.users.get(rule.created_by)
        return RuleView(rule, space, category, creator, can_manage=True)

    # ------------------------------------------------------------------ manage
    async def pause(self, user: User, rule_id: int) -> RuleView:
        view = await self.get(user, rule_id)
        view.rule.active = False
        view.rule.paused_reason = None
        await self.session.flush()
        return view

    async def resume(self, user: User, rule_id: int) -> RuleView:
        """Resume from the next due date (missed dates are not replayed). The creator must
        still be allowed to add records in an active space."""
        view = await self.get(user, rule_id)
        rule, space = view.rule, view.space
        if space.is_archived:
            raise SpaceArchivedError(f"space {space.id} is archived")
        membership = await self.memberships.get(space.id, rule.created_by)
        if membership is None or not is_allowed(membership.role, Action.ADD_RECORD, space.type):
            raise PermissionDeniedError(
                membership.role if membership else None, Action.ADD_RECORD, space.type
            )
        rule.active = True
        rule.paused_reason = None
        rule.next_run_at = first_run(rule.frequency, rule.day, self.clock(), rule_tz(rule))
        await self.session.flush()
        return view

    async def delete(self, user: User, rule_id: int) -> RuleView:
        view = await self.get(user, rule_id)
        await self.rules.delete(view.rule)
        await self.session.flush()
        return view

    # ------------------------------------------------------------------ cron
    def _auto_pause(self, rule: RecurringRule, reason: RecurringPauseReason) -> None:
        rule.active = False
        rule.paused_reason = reason
        log.info("recurring.paused", rule_id=rule.id, reason=reason.value)

    async def run_due(self, limit: int = CLAIM_BATCH) -> list[DueDraft]:
        """Create today's drafts for every due rule (arq cron). Idempotent: due rules are
        row-locked (SKIP LOCKED) and moved to their next date in the same transaction.

        A rule that was due several times while the worker was down creates one draft, not one
        per missed date.
        """
        now = self.clock()
        created: list[DueDraft] = []
        for rule in await self.rules.claim_due(now, limit):
            rule_id = rule.id
            try:
                async with self.session.begin_nested():
                    draft = await self._draft_for(rule, now)
            except Exception:  # one broken rule must not stop the others
                log.exception("recurring.draft_failed", rule_id=rule_id)
                await self.rules.postpone(rule_id, now + RETRY_DELAY)
                continue
            rule.next_run_at = following_run(rule.frequency, rule.day, now, rule_tz(rule))
            rule.last_run_at = now
            if draft is not None:
                created.append(draft)
        await self.session.flush()
        return created

    async def _draft_for(self, rule: RecurringRule, now: datetime) -> DueDraft | None:
        space = await self.spaces_repo.get(rule.space_id)
        creator = await self.users.get(rule.created_by)
        membership = await self.memberships.get(rule.space_id, rule.created_by)
        if space is None or creator is None:  # pragma: no cover - FK cascades remove the rule
            return None
        if membership is None:
            self._auto_pause(rule, RecurringPauseReason.LEFT_SPACE)
            return None
        if space.is_archived:
            self._auto_pause(rule, RecurringPauseReason.SPACE_ARCHIVED)
            return None
        if not is_allowed(membership.role, Action.ADD_RECORD, space.type):
            self._auto_pause(rule, RecurringPauseReason.NO_PERMISSION)
            return None
        parsed = ParsedTransaction(
            kind=rule.kind,
            amount=from_minor(rule.amount_minor, rule.currency),
            currency=rule.currency,
            merchant=rule.merchant,
            note=rule.note,
            occurred_at=now,
            category_id=rule.category_id,
        )
        view = await self.drafts.create(creator, parsed, space_id=space.id, source=Source.RECURRING)
        log.info("recurring.draft_created", rule_id=rule.id, draft_id=view.id)
        return DueDraft(user=creator, draft_id=view.id, rule_id=rule.id)


__all__ = ["DueDraft", "RecurringService", "RuleView", "can_manage_rule"]
