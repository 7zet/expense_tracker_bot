from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import Select, and_, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert

from app.domain.enums import DraftStatus, TransactionKind
from app.models import Draft, RawInput, Space, SpaceHint, Transaction
from app.repositories.base import Repository


class RawInputRepository(Repository):
    async def add(self, raw: RawInput) -> RawInput:
        self.session.add(raw)
        await self.session.flush()
        return raw


class DraftRepository(Repository):
    async def get(self, draft_id: int, *, lock: bool = False) -> Draft | None:
        """`lock=True`: `SELECT … FOR UPDATE` with fresh values, so two taps on one card are
        handled one after the other and the second sees what the first did."""
        if not lock:
            return await self.session.get(Draft, draft_id)
        return await self.session.get(Draft, draft_id, with_for_update=True, populate_existing=True)

    async def add(self, draft: Draft) -> Draft:
        self.session.add(draft)
        await self.session.flush()
        return draft

    async def get_by_transaction(self, transaction_id: int) -> Draft | None:
        return (
            await self.session.scalars(select(Draft).where(Draft.transaction_id == transaction_id))
        ).first()

    async def find_by_dedup_hash(self, user_id: int, dedup_hash: str) -> list[Draft]:
        """Drafts of earlier forwards of the same notification, newest first."""
        stmt = (
            select(Draft)
            .where(Draft.user_id == user_id, Draft.dedup_hash == dedup_hash)
            .order_by(Draft.id.desc())
        )
        return list((await self.session.scalars(stmt)).all())

    async def lock_dedup_hash(self, dedup_hash: str) -> None:
        """Serialize concurrent forwards of the same notification until the transaction ends
        (a burst can deliver two copies at once; the second waits and then sees the first)."""
        key = int.from_bytes(bytes.fromhex(dedup_hash[:16]), "big", signed=True)
        await self.session.execute(select(func.pg_advisory_xact_lock(key)))

    async def list_batch(self, user_id: int, batch_id: str, *, lock: bool = False) -> list[Draft]:
        stmt = (
            select(Draft)
            .where(Draft.user_id == user_id, Draft.batch_id == batch_id)
            .order_by(Draft.id)
        )
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return list((await self.session.scalars(stmt)).all())

    async def set_batch(self, user_id: int, draft_ids: Sequence[int], batch_id: str) -> None:
        await self.session.execute(
            update(Draft)
            .where(Draft.user_id == user_id, Draft.id.in_(list(draft_ids)))
            .values(batch_id=batch_id)
            .execution_options(synchronize_session=False)
        )

    async def cancel_pending_for_space(self, space_id: int) -> int:
        """Close pending drafts that target `space_id` (before the space is deleted)."""
        result = await self.session.execute(
            update(Draft)
            .where(
                Draft.status == DraftStatus.PENDING,
                Draft.payload["space_id"].as_integer() == space_id,
            )
            .values(status=DraftStatus.CANCELLED)
            .execution_options(synchronize_session=False)
        )
        return int(result.rowcount or 0)  # type: ignore[attr-defined]

    async def expire_pending(self, now: datetime) -> int:
        result = await self.session.execute(
            update(Draft)
            .where(Draft.status == DraftStatus.PENDING, Draft.expires_at < now)
            .values(status=DraftStatus.EXPIRED)
            .execution_options(synchronize_session=False)
        )
        return int(result.rowcount or 0)  # type: ignore[attr-defined]


@dataclass(frozen=True, slots=True)
class CategoryTotal:
    category_id: int | None
    kind: TransactionKind
    total_minor: int
    count: int


@dataclass(frozen=True, slots=True)
class MerchantTotal:
    merchant: str
    total_minor: int
    count: int


@dataclass(frozen=True, slots=True)
class MemberTotal:
    user_id: int | None  # None: records of a deleted account
    total_minor: int
    count: int


@dataclass(frozen=True, slots=True)
class DayTotal:
    day: date  # local calendar day (in the time zone the query was asked for)
    kind: TransactionKind
    total_minor: int


@dataclass(frozen=True, slots=True)
class TransactionFilter:
    """Filters of the Mini App transaction list. `before` = keyset cursor (occurred_at, id)."""

    space_ids: Sequence[int]
    category_id: int | None = None
    created_by: int | None = None
    kind: TransactionKind | None = None
    start: datetime | None = None
    end: datetime | None = None
    before: tuple[datetime, int] | None = None


class TransactionRepository(Repository):
    async def get(self, transaction_id: int, *, lock: bool = False) -> Transaction | None:
        """`lock=True`: row lock + fresh values, for read-check-write use-cases."""
        if not lock:
            return await self.session.get(Transaction, transaction_id)
        return await self.session.get(
            Transaction, transaction_id, with_for_update=True, populate_existing=True
        )

    async def add(self, transaction: Transaction) -> Transaction:
        self.session.add(transaction)
        await self.session.flush()
        return transaction

    async def list_recent(self, space_id: int, limit: int) -> Sequence[Transaction]:
        stmt = (
            select(Transaction)
            .where(Transaction.space_id == space_id, Transaction.deleted_at.is_(None))
            .order_by(Transaction.occurred_at.desc(), Transaction.id.desc())
            .limit(limit)
        )
        return (await self.session.scalars(stmt)).all()

    async def count_for_space(self, space_id: int) -> int:
        """Live (not soft-deleted) records of a space."""
        stmt = select(func.count()).where(
            Transaction.space_id == space_id, Transaction.deleted_at.is_(None)
        )
        return int((await self.session.execute(stmt)).scalar_one())

    async def count_by_author_outside(self, user_id: int, space_ids: Sequence[int]) -> int:
        """Live records the user added to spaces other than `space_ids`."""
        stmt = select(func.count()).where(
            Transaction.created_by == user_id,
            Transaction.deleted_at.is_(None),
            Transaction.space_id.not_in(list(space_ids)),
        )
        return int((await self.session.execute(stmt)).scalar_one())

    async def purge_deleted_by_author(self, user_id: int) -> None:
        """Hard delete the records the user had already (soft-)deleted."""
        await self.session.execute(
            delete(Transaction)
            .where(Transaction.created_by == user_id, Transaction.deleted_at.is_not(None))
            .execution_options(synchronize_session=False)
        )

    async def list_needing_fx(self, limit: int) -> list[tuple[Transaction, str]]:
        """Live records with a pending or stale FX snapshot, with their space's base currency.

        Row-locked; a record someone is editing right now is skipped (the next run gets it), so
        a converted amount never belongs to an older version of the record."""
        stmt = (
            select(Transaction, Space.base_currency)
            .join(Space, Space.id == Transaction.space_id)
            .where(
                Transaction.deleted_at.is_(None),
                or_(Transaction.base_amount_minor.is_(None), Transaction.fx_stale.is_(True)),
            )
            .order_by(Transaction.id)
            .limit(limit)
            .with_for_update(of=Transaction, skip_locked=True)
            .execution_options(populate_existing=True)
        )
        return [(row[0], row[1]) for row in (await self.session.execute(stmt)).all()]

    @staticmethod
    def _in_range[S: Select[Any]](stmt: S, space_id: int, start: datetime, end: datetime) -> S:
        return stmt.where(
            Transaction.space_id == space_id,
            Transaction.deleted_at.is_(None),
            Transaction.occurred_at >= start,
            Transaction.occurred_at < end,
        )

    async def totals_by_category(
        self, space_id: int, start: datetime, end: datetime
    ) -> list[CategoryTotal]:
        """Sums in the space's base currency; rows with a pending FX rate are excluded."""
        stmt = self._in_range(
            select(
                Transaction.category_id,
                Transaction.kind,
                func.sum(Transaction.base_amount_minor),
                func.count(),
            ),
            space_id,
            start,
            end,
        ).where(Transaction.base_amount_minor.is_not(None))
        stmt = stmt.group_by(Transaction.category_id, Transaction.kind)
        rows = (await self.session.execute(stmt)).all()
        return [
            CategoryTotal(category_id=r[0], kind=r[1], total_minor=int(r[2] or 0), count=int(r[3]))
            for r in rows
        ]

    async def top_merchants(
        self, space_id: int, start: datetime, end: datetime, limit: int
    ) -> list[MerchantTotal]:
        total = func.sum(Transaction.base_amount_minor)
        stmt = self._in_range(
            select(func.max(Transaction.merchant), total, func.count()),
            space_id,
            start,
            end,
        ).where(
            Transaction.kind == TransactionKind.EXPENSE,
            Transaction.base_amount_minor.is_not(None),
            Transaction.merchant_normalized.is_not(None),
        )
        stmt = (
            stmt.group_by(Transaction.merchant_normalized)
            .order_by(total.desc(), func.max(Transaction.merchant))
            .limit(limit)
        )
        rows = (await self.session.execute(stmt)).all()
        return [MerchantTotal(str(r[0]), int(r[1] or 0), int(r[2])) for r in rows]

    async def totals_by_member(
        self, space_id: int, start: datetime, end: datetime
    ) -> list[MemberTotal]:
        """Expenses per member who added them (base currency; pending FX rows excluded)."""
        total = func.sum(Transaction.base_amount_minor)
        stmt = self._in_range(
            select(Transaction.created_by, total, func.count()), space_id, start, end
        ).where(
            Transaction.kind == TransactionKind.EXPENSE,
            Transaction.base_amount_minor.is_not(None),
        )
        stmt = stmt.group_by(Transaction.created_by).order_by(total.desc(), Transaction.created_by)
        rows = (await self.session.execute(stmt)).all()
        return [
            MemberTotal(None if r[0] is None else int(r[0]), int(r[1] or 0), int(r[2]))
            for r in rows
        ]

    async def count_pending_fx(self, space_id: int, start: datetime, end: datetime) -> int:
        stmt = self._in_range(select(func.count()), space_id, start, end).where(
            Transaction.base_amount_minor.is_(None)
        )
        return int((await self.session.execute(stmt)).scalar_one())

    async def daily_totals(
        self, space_id: int, start: datetime, end: datetime, tz_name: str
    ) -> list[DayTotal]:
        """Sums per local day and kind (base currency; pending FX rows excluded)."""
        day = func.date(func.timezone(tz_name, Transaction.occurred_at))
        stmt = self._in_range(
            select(day, Transaction.kind, func.sum(Transaction.base_amount_minor)),
            space_id,
            start,
            end,
        ).where(Transaction.base_amount_minor.is_not(None))
        stmt = stmt.group_by(day, Transaction.kind).order_by(day)
        rows = (await self.session.execute(stmt)).all()
        return [DayTotal(r[0], r[1], int(r[2] or 0)) for r in rows]

    async def list_for_export(
        self, space_id: int, start: datetime | None, end: datetime | None, limit: int
    ) -> Sequence[Transaction]:
        """Live records of a space, oldest first (CSV export)."""
        stmt = select(Transaction).where(
            Transaction.space_id == space_id, Transaction.deleted_at.is_(None)
        )
        if start is not None:
            stmt = stmt.where(Transaction.occurred_at >= start)
        if end is not None:
            stmt = stmt.where(Transaction.occurred_at < end)
        stmt = stmt.order_by(Transaction.occurred_at, Transaction.id).limit(limit)
        return (await self.session.scalars(stmt)).all()

    async def list_filtered(self, flt: TransactionFilter, limit: int) -> Sequence[Transaction]:
        """Live records, newest first (keyset pagination on occurred_at, id)."""
        if not flt.space_ids:
            return []
        stmt = select(Transaction).where(
            Transaction.space_id.in_(list(flt.space_ids)), Transaction.deleted_at.is_(None)
        )
        if flt.category_id is not None:
            stmt = stmt.where(Transaction.category_id == flt.category_id)
        if flt.created_by is not None:
            stmt = stmt.where(Transaction.created_by == flt.created_by)
        if flt.kind is not None:
            stmt = stmt.where(Transaction.kind == flt.kind)
        if flt.start is not None:
            stmt = stmt.where(Transaction.occurred_at >= flt.start)
        if flt.end is not None:
            stmt = stmt.where(Transaction.occurred_at < flt.end)
        if flt.before is not None:
            moment, last_id = flt.before
            stmt = stmt.where(
                or_(
                    Transaction.occurred_at < moment,
                    and_(Transaction.occurred_at == moment, Transaction.id < last_id),
                )
            )
        stmt = stmt.order_by(Transaction.occurred_at.desc(), Transaction.id.desc()).limit(limit)
        return (await self.session.scalars(stmt)).all()


class SpaceHintRepository(Repository):
    async def record(
        self, user_id: int, merchant_normalized: str, space_id: int, category_id: int | None
    ) -> None:
        """Upsert: +1 hit for (user, merchant, space) and remember the category used."""
        stmt = insert(SpaceHint).values(
            user_id=user_id,
            merchant_normalized=merchant_normalized,
            space_id=space_id,
            category_id=category_id,
            hits=1,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[SpaceHint.user_id, SpaceHint.merchant_normalized, SpaceHint.space_id],
            set_={
                "hits": SpaceHint.hits + 1,
                "category_id": func.coalesce(stmt.excluded.category_id, SpaceHint.category_id),
                "updated_at": func.now(),
            },
        )
        await self.session.execute(stmt)

    async def forget(self, user_id: int, merchant_normalized: str, space_id: int) -> None:
        """Undo one hit (an undone save must not teach anything)."""
        key = and_(
            SpaceHint.user_id == user_id,
            SpaceHint.merchant_normalized == merchant_normalized,
            SpaceHint.space_id == space_id,
        )
        await self.session.execute(
            update(SpaceHint)
            .where(key)
            .values(hits=SpaceHint.hits - 1)
            .execution_options(synchronize_session=False)
        )
        await self.session.execute(
            delete(SpaceHint)
            .where(key, SpaceHint.hits <= 0)
            .execution_options(synchronize_session=False)
        )

    async def list_for_merchant(
        self, user_id: int, merchant_normalized: str
    ) -> Sequence[SpaceHint]:
        stmt = (
            select(SpaceHint)
            .where(
                SpaceHint.user_id == user_id,
                SpaceHint.merchant_normalized == merchant_normalized,
            )
            .order_by(SpaceHint.hits.desc())
            .execution_options(populate_existing=True)
        )
        return (await self.session.scalars(stmt)).all()
