"""Transaction use-cases: save a draft, undo, soft delete, edit, list recent.

FX (Phase 2): a transaction in the space's base currency gets `base_amount_minor = amount_minor`
and rate 1; any other currency is stored with NULL FX fields ("rate pending") — Phase 3 fills
them from CBU rates.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, timedelta
from decimal import Decimal
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.domain.enums import DraftStatus, Role
from app.domain.merchant import merchant_normalize
from app.domain.money import to_minor
from app.domain.permissions import (
    Action,
    PermissionDeniedError,
    can_modify_record,
    ensure_allowed,
)
from app.models import Category, Draft, Space, Transaction, User
from app.repositories import (
    CategoryRepository,
    DraftRepository,
    SpaceHintRepository,
    TransactionRepository,
)
from app.services.drafts import (
    Clock,
    DraftService,
    clean_note,
    move_to_date,
    parse_amount_input,
    user_tz,
    utcnow,
)
from app.services.errors import NotFoundError, SpaceArchivedError, UndoExpiredError
from app.services.spaces import SpaceService

FX_SOURCE_SAME_CURRENCY: Final = "same_currency"
RECENT_LIMIT: Final = 10


@dataclass(frozen=True, slots=True)
class TransactionView:
    transaction: Transaction
    space: Space
    category: Category | None
    role: Role

    @property
    def id(self) -> int:
        return self.transaction.id

    @property
    def rate_pending(self) -> bool:
        return self.transaction.base_amount_minor is None


def apply_fx(transaction: Transaction, base_currency: str) -> None:
    """Snapshot the base-currency amount; NULL fields mean "rate pending" (Phase 3)."""
    if transaction.currency == base_currency:
        transaction.base_amount_minor = transaction.amount_minor
        transaction.fx_rate = Decimal(1)
        transaction.fx_date = transaction.occurred_at.astimezone(UTC).date()
        transaction.fx_source = FX_SOURCE_SAME_CURRENCY
    else:
        transaction.base_amount_minor = None
        transaction.fx_rate = None
        transaction.fx_date = None
        transaction.fx_source = None


class TransactionService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        undo_window: timedelta | None = None,
        clock: Clock = utcnow,
    ) -> None:
        self.session = session
        self.transactions = TransactionRepository(session)
        self.drafts_repo = DraftRepository(session)
        self.hints = SpaceHintRepository(session)
        self.categories = CategoryRepository(session)
        self.spaces = SpaceService(session)
        self.drafts = DraftService(session, clock=clock)
        self.undo_window = undo_window or timedelta(minutes=get_settings().undo_window_minutes)
        self.clock = clock

    # ------------------------------------------------------------------ create
    async def create_from_draft(self, user: User, draft_id: int) -> TransactionView:
        view = await self.drafts.get_pending_view(user, draft_id)
        payload = view.payload
        space, role = await self.spaces.get_for_member(user, payload.space_id)
        ensure_allowed(role, Action.ADD_RECORD, space.type)
        if space.is_archived:
            raise SpaceArchivedError(f"space {space.id} is archived")
        category = view.category if view.category and view.category.space_id == space.id else None

        merchant_key = merchant_normalize(payload.merchant)
        transaction = Transaction(
            space_id=space.id,
            created_by=user.id,
            kind=payload.kind,
            amount_minor=to_minor(payload.amount, payload.currency),
            currency=payload.currency,
            category_id=category.id if category else None,
            merchant=payload.merchant,
            merchant_normalized=merchant_key,
            note=payload.note,
            occurred_at=payload.occurred_at,
            source=view.draft.source,
            ai_confidence=payload.confidence.overall(),
            raw_input_id=view.draft.raw_input_id,
        )
        apply_fx(transaction, space.base_currency)
        await self.transactions.add(transaction)

        view.draft.status = DraftStatus.SAVED
        view.draft.transaction_id = transaction.id
        if merchant_key:  # learn from the user's choice (CLAUDE.md §2.4)
            await self.hints.record(user.id, merchant_key, space.id, transaction.category_id)
        await self.session.flush()
        return TransactionView(transaction, space, category, role)

    # ------------------------------------------------------------------ undo / delete
    async def undo(self, user: User, transaction_id: int) -> Draft | None:
        """Undo a save within the undo window. Returns the draft (pending again) if any."""
        transaction = await self.transactions.get(transaction_id)
        if transaction is None or transaction.created_by != user.id:
            raise NotFoundError(f"transaction {transaction_id} not found")
        if transaction.is_deleted or self.clock() - transaction.created_at > self.undo_window:
            raise UndoExpiredError(f"transaction {transaction_id} can no longer be undone")
        transaction.deleted_at = self.clock()
        if transaction.merchant_normalized:
            await self.hints.forget(user.id, transaction.merchant_normalized, transaction.space_id)
        draft = await self.drafts_repo.get_by_transaction(transaction.id)
        if draft is not None:
            draft.status = DraftStatus.PENDING
            draft.transaction_id = None
        await self.session.flush()
        return draft

    async def _get_member_view(self, user: User, transaction_id: int) -> TransactionView:
        transaction = await self.transactions.get(transaction_id)
        if transaction is None or transaction.is_deleted:
            raise NotFoundError(f"transaction {transaction_id} not found")
        space, role = await self.spaces.get_for_member(user, transaction.space_id)
        category = (
            await self.categories.get(transaction.category_id) if transaction.category_id else None
        )
        return TransactionView(transaction, space, category, role)

    async def get(self, user: User, transaction_id: int) -> TransactionView:
        view = await self._get_member_view(user, transaction_id)
        ensure_allowed(view.role, Action.VIEW_SPACE, view.space.type)
        return view

    async def _get_modifiable(
        self, user: User, transaction_id: int, *, delete: bool = False
    ) -> TransactionView:
        view = await self._get_member_view(user, transaction_id)
        is_own = view.transaction.created_by == user.id
        if not can_modify_record(view.role, is_own=is_own, delete=delete):
            action = (
                (Action.DELETE_OWN_RECORD if is_own else Action.DELETE_ANY_RECORD)
                if delete
                else (Action.EDIT_OWN_RECORD if is_own else Action.EDIT_ANY_RECORD)
            )
            raise PermissionDeniedError(view.role, action, view.space.type)
        if view.space.is_archived:
            raise SpaceArchivedError(f"space {view.space.id} is archived")
        return view

    async def delete(self, user: User, transaction_id: int) -> TransactionView:
        """Soft delete (own records: member+, anyone's: admin+)."""
        view = await self._get_modifiable(user, transaction_id, delete=True)
        view.transaction.deleted_at = self.clock()
        await self.session.flush()
        return view

    # ------------------------------------------------------------------ edit
    async def _refresh(self, view: TransactionView) -> TransactionView:
        await self.session.flush()
        await self.session.refresh(view.transaction)
        category = (
            await self.categories.get(view.transaction.category_id)
            if view.transaction.category_id
            else None
        )
        return TransactionView(view.transaction, view.space, category, view.role)

    async def set_amount(self, user: User, transaction_id: int, text: str) -> TransactionView:
        view = await self._get_modifiable(user, transaction_id)
        amount, currency = parse_amount_input(text, view.transaction.currency)
        view.transaction.amount_minor = to_minor(amount, currency)
        view.transaction.currency = currency
        apply_fx(view.transaction, view.space.base_currency)
        return await self._refresh(view)

    async def set_note(self, user: User, transaction_id: int, text: str) -> TransactionView:
        view = await self._get_modifiable(user, transaction_id)
        view.transaction.note = clean_note(text)
        return await self._refresh(view)

    async def set_date(self, user: User, transaction_id: int, text: str) -> TransactionView:
        view = await self._get_modifiable(user, transaction_id)
        view.transaction.occurred_at = move_to_date(
            view.transaction.occurred_at, text, user_tz(user), self.clock()
        )
        apply_fx(view.transaction, view.space.base_currency)
        return await self._refresh(view)

    async def set_category(
        self, user: User, transaction_id: int, category_id: int
    ) -> TransactionView:
        view = await self._get_modifiable(user, transaction_id)
        category = await self.categories.get(category_id)
        if category is None or category.space_id != view.space.id or category.archived_at:
            raise NotFoundError(f"category {category_id} not in space {view.space.id}")
        view.transaction.category_id = category.id
        view.transaction.kind = category.kind
        return await self._refresh(view)

    async def categories_for(self, user: User, transaction_id: int) -> list[Category]:
        view = await self._get_modifiable(user, transaction_id)
        items = await self.categories.list_for_space(view.space.id)
        return sorted(items, key=lambda c: (c.kind is not view.transaction.kind, c.id))

    # ------------------------------------------------------------------ list
    async def list_recent(
        self, user: User, space_id: int, limit: int = RECENT_LIMIT
    ) -> list[TransactionView]:
        space, role = await self.spaces.get_for_member(user, space_id)
        ensure_allowed(role, Action.VIEW_SPACE, space.type)
        rows = await self.transactions.list_recent(space.id, limit)
        category_ids = {t.category_id for t in rows if t.category_id}
        categories = (
            {c.id: c for c in await self.categories.list_for_space(space.id, include_archived=True)}
            if category_ids
            else {}
        )
        return [TransactionView(t, space, categories.get(t.category_id or 0), role) for t in rows]
