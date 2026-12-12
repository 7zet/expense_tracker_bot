"""Transaction use-cases: save a draft, undo, soft delete, edit, list recent, FX backfill.

FX snapshot: on save (and when amount/currency/date change) the amount is
converted into the space's base currency with the rate of the CBU day of `occurred_at`; rate,
rate date and source are stored and never recomputed. Exceptions:
- no rate known at all (or no FX service) → FX fields stay NULL ("rate pending");
- both sources down → last known rate, `fx_stale = true`.
:meth:`TransactionService.backfill_fx` later fills pending rows and re-snapshots stale ones.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.domain.enums import DraftStatus, Role, SpaceType, TransactionKind
from app.domain.fx import fx_day
from app.domain.merchant import merchant_normalize
from app.domain.money import Money, to_minor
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
    TransactionFilter,
    TransactionRepository,
    UserRepository,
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
from app.services.errors import (
    InvalidInputError,
    NotFoundError,
    SpaceArchivedError,
    UndoExpiredError,
)
from app.services.fx import (
    Conversion,
    FxQuote,
    FxRateUnavailableError,
    FxService,
    same_currency_quote,
)
from app.services.spaces import SpaceService

RECENT_LIMIT: Final = 10
BACKFILL_BATCH: Final = 500
PAGE_LIMIT_MAX: Final = 100


@dataclass(frozen=True, slots=True)
class TransactionView:
    transaction: Transaction
    space: Space
    category: Category | None
    role: Role
    # Who added the record — filled for shared spaces only.
    # None in a shared space: the author deleted their account.
    author: User | None = None

    @property
    def id(self) -> int:
        return self.transaction.id

    def can_modify(self, user_id: int, *, delete: bool = False) -> bool:
        """May `user_id` (whose role in the space is `self.role`) edit / delete this record?"""
        if self.space.is_archived:
            return False
        is_own = self.transaction.created_by == user_id
        return can_modify_record(self.role, is_own=is_own, delete=delete)

    @property
    def author_deleted(self) -> bool:
        return self.transaction.created_by is None

    @property
    def rate_pending(self) -> bool:
        return self.transaction.base_amount_minor is None

    @property
    def conversion(self) -> Conversion | None:
        """The stored FX snapshot (None: same currency or rate pending)."""
        t = self.transaction
        if (
            t.currency == self.space.base_currency
            or t.base_amount_minor is None
            or t.fx_rate is None
            or t.fx_date is None
        ):
            return None
        quote = FxQuote(
            currency=t.currency,
            base=self.space.base_currency,
            rate=t.fx_rate,
            rate_date=t.fx_date,
            source=t.fx_source or "",
            stale=t.fx_stale,
        )
        return Conversion(t.base_amount_minor, self.space.base_currency, quote)


@dataclass(frozen=True, slots=True)
class TransactionQuery:
    """Mini App list filters. Dates are local calendar days of the acting user (inclusive)."""

    space_id: int | None = None  # None: every space the user is a member of
    category_id: int | None = None
    member_id: int | None = None
    kind: TransactionKind | None = None
    date_from: date | None = None
    date_to: date | None = None


@dataclass(frozen=True, slots=True)
class TransactionPage:
    items: list[TransactionView]
    next_cursor: str | None


def encode_cursor(transaction: Transaction) -> str:
    raw = f"{transaction.occurred_at.astimezone(UTC).isoformat()}|{transaction.id}"
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, int]:
    """Opaque keyset cursor → (occurred_at, id). Raises InvalidInputError."""
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        moment, _, last_id = raw.partition("|")
        parsed = datetime.fromisoformat(moment)
        if parsed.tzinfo is None:
            raise ValueError("naive cursor")
        before_id = int(last_id)
        if not 1970 <= parsed.year <= 2200 or not 0 < before_id < 2**63:
            raise ValueError("cursor out of range")
        return parsed, before_id
    except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
        raise InvalidInputError("cursor") from exc


@dataclass(frozen=True, slots=True)
class BackfillResult:
    filled: int  # "rate pending" rows that got a rate
    refreshed: int  # stale snapshots replaced by a fresh rate
    remaining: int  # still pending or still stale


def snapshot_fx(transaction: Transaction, quote: FxQuote | None, base_currency: str) -> None:
    """Write the base-currency amount and the rate used; `None` = "rate pending"."""
    if quote is None:
        transaction.base_amount_minor = None
        transaction.fx_rate = None
        transaction.fx_date = None
        transaction.fx_source = None
        transaction.fx_stale = False
        return
    converted = Money(transaction.amount_minor, transaction.currency).convert(
        quote.rate, base_currency
    )
    transaction.base_amount_minor = converted.amount_minor
    transaction.fx_rate = quote.rate
    transaction.fx_date = quote.rate_date
    transaction.fx_source = quote.source
    transaction.fx_stale = quote.stale


class TransactionService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        undo_window: timedelta | None = None,
        clock: Clock = utcnow,
        fx: FxService | None = None,
    ) -> None:
        self.session = session
        self.fx = fx
        self.transactions = TransactionRepository(session)
        self.drafts_repo = DraftRepository(session)
        self.hints = SpaceHintRepository(session)
        self.categories = CategoryRepository(session)
        self.spaces = SpaceService(session)
        self.users = UserRepository(session)
        self.drafts = DraftService(session, clock=clock, fx=fx)
        self.undo_window = undo_window or timedelta(minutes=get_settings().undo_window_minutes)
        self.clock = clock

    # ------------------------------------------------------------------ FX
    async def _quote_for(self, transaction: Transaction, base_currency: str) -> FxQuote | None:
        day = fx_day(transaction.occurred_at)
        if transaction.currency == base_currency:
            return same_currency_quote(base_currency, day)
        if self.fx is None:
            return None
        try:
            return await self.fx.quote(transaction.currency, base_currency, day)
        except FxRateUnavailableError:
            return None

    async def apply_fx(self, transaction: Transaction, base_currency: str) -> None:
        snapshot_fx(transaction, await self._quote_for(transaction, base_currency), base_currency)

    async def backfill_fx(self, limit: int = BACKFILL_BATCH) -> BackfillResult:
        """Fill "rate pending" rows and re-snapshot stale ones (arq job, after each FX fetch)."""
        filled = refreshed = remaining = 0
        for transaction, base_currency in await self.transactions.list_needing_fx(limit):
            was_pending = transaction.base_amount_minor is None
            quote = await self._quote_for(transaction, base_currency)
            if quote is None or (quote.stale and not was_pending):
                remaining += 1  # nothing better than what is stored
                continue
            snapshot_fx(transaction, quote, base_currency)
            if quote.stale:
                remaining += 1
            if was_pending:
                filled += 1
            else:
                refreshed += 1
        await self.session.flush()
        return BackfillResult(filled=filled, refreshed=refreshed, remaining=remaining)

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
        await self.apply_fx(transaction, space.base_currency)
        await self.transactions.add(transaction)

        view.draft.status = DraftStatus.SAVED
        view.draft.transaction_id = transaction.id
        if merchant_key:  # learn from the user's choice
            await self.hints.record(user.id, merchant_key, space.id, transaction.category_id)
        await self.session.flush()
        return TransactionView(transaction, space, category, role, self._author(space, user))

    @staticmethod
    def _author(space: Space, user: User | None) -> User | None:
        return None if space.type is SpaceType.PERSONAL else user

    async def _authors(self, space: Space, user_ids: set[int | None]) -> dict[int | None, User]:
        if space.type is SpaceType.PERSONAL:
            return {}
        return await self._users_by_id(user_ids)

    async def _users_by_id(self, user_ids: set[int | None]) -> dict[int | None, User]:
        """`None` (the author deleted their account) is simply not in the result."""
        known = sorted(i for i in user_ids if i is not None)
        return {u.id: u for u in await self.users.list_by_ids(known)}

    # ------------------------------------------------------------------ undo / delete
    async def undo(self, user: User, transaction_id: int) -> Draft | None:
        """Undo a save within the undo window. Returns the draft (pending again) if any."""
        transaction = await self.transactions.get(transaction_id, lock=True)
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

    async def _get_member_view(
        self, user: User, transaction_id: int, *, lock: bool = False
    ) -> TransactionView:
        transaction = await self.transactions.get(transaction_id, lock=lock)
        if transaction is None or transaction.is_deleted:
            raise NotFoundError(f"transaction {transaction_id} not found")
        space, role = await self.spaces.get_for_member(user, transaction.space_id)
        category = (
            await self.categories.get(transaction.category_id) if transaction.category_id else None
        )
        authors = await self._authors(space, {transaction.created_by})
        return TransactionView(
            transaction, space, category, role, authors.get(transaction.created_by)
        )

    async def get(self, user: User, transaction_id: int, *, lock: bool = False) -> TransactionView:
        view = await self._get_member_view(user, transaction_id, lock=lock)
        ensure_allowed(view.role, Action.VIEW_SPACE, view.space.type)
        return view

    async def _get_modifiable(
        self, user: User, transaction_id: int, *, delete: bool = False
    ) -> TransactionView:
        view = await self._get_member_view(user, transaction_id, lock=True)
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
        return TransactionView(view.transaction, view.space, category, view.role, view.author)

    async def set_amount(self, user: User, transaction_id: int, text: str) -> TransactionView:
        view = await self._get_modifiable(user, transaction_id)
        amount, currency = parse_amount_input(text, view.transaction.currency)
        view.transaction.amount_minor = to_minor(amount, currency)
        view.transaction.currency = currency
        await self.apply_fx(view.transaction, view.space.base_currency)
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
        await self.apply_fx(view.transaction, view.space.base_currency)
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
        authors = await self._authors(space, {t.created_by for t in rows})
        return [
            TransactionView(
                t, space, categories.get(t.category_id or 0), role, authors.get(t.created_by)
            )
            for t in rows
        ]

    async def list_page(
        self, user: User, query: TransactionQuery, *, cursor: str | None = None, limit: int = 30
    ) -> TransactionPage:
        """Filtered records across the user's spaces, newest first (keyset pagination)."""
        limit = max(1, min(limit, PAGE_LIMIT_MAX))
        if query.space_id is not None:
            space, role = await self.spaces.get_for_member(user, query.space_id)
            ensure_allowed(role, Action.VIEW_SPACE, space.type)
            spaces = {space.id: (space, role)}
        else:
            spaces = {
                v.space.id: (v.space, v.role)
                for v in await self.spaces.list_for_user(user, include_archived=True)
            }
        tz = user_tz(user)
        try:
            start = (
                datetime.combine(query.date_from, datetime.min.time(), tzinfo=tz)
                if query.date_from
                else None
            )
            end = (
                datetime.combine(query.date_to + timedelta(days=1), datetime.min.time(), tzinfo=tz)
                if query.date_to
                else None
            )
        except OverflowError as exc:
            raise InvalidInputError("date") from exc
        rows = await self.transactions.list_filtered(
            TransactionFilter(
                space_ids=sorted(spaces),
                category_id=query.category_id,
                created_by=query.member_id,
                kind=query.kind,
                start=start,
                end=end,
                before=decode_cursor(cursor) if cursor else None,
            ),
            limit + 1,
        )
        has_more = len(rows) > limit
        rows = rows[:limit]
        category_ids = sorted({t.category_id for t in rows if t.category_id})
        categories = {
            c.id: c
            for c in await self.categories.list_by_ids(category_ids)  # incl. archived ones
        }
        # Who added a record is shown in shared spaces only.
        shared = {
            sid for sid, (space, _role) in spaces.items() if space.type is not SpaceType.PERSONAL
        }
        authors = await self._users_by_id({t.created_by for t in rows if t.space_id in shared})
        items = [
            TransactionView(
                t,
                spaces[t.space_id][0],
                categories.get(t.category_id or 0),
                spaces[t.space_id][1],
                authors.get(t.created_by) if t.space_id in shared else None,
            )
            for t in rows
        ]
        next_cursor = encode_cursor(rows[-1]) if has_more and rows else None
        return TransactionPage(items, next_cursor)

    async def move_to_space(
        self, user: User, transaction_id: int, space_id: int
    ) -> TransactionView:
        """Move one's **own** record to another writable space.

        The category is re-mapped by name + kind (ids are per space) and the FX snapshot is
        retaken in the new space's base currency. Someone else's record never leaves its space:
        admins may fix its category / note, but not take it away from the other members.
        """
        view = await self._get_modifiable(user, transaction_id)
        if view.space.id == space_id:
            return view
        if view.transaction.created_by != user.id:
            raise PermissionDeniedError(view.role, Action.EDIT_ANY_RECORD, view.space.type)
        target, role = await self.drafts.writable_space(user, space_id)
        category = await self.drafts.category_in_space(
            view.transaction.category_id, target.id, view.transaction.kind
        )
        view.transaction.space_id = target.id
        view.transaction.category_id = category.id if category else None
        await self.apply_fx(view.transaction, target.base_currency)
        await self.session.flush()
        await self.session.refresh(view.transaction)
        return TransactionView(view.transaction, target, category, role, self._author(target, user))
