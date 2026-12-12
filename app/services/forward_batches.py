"""Drafts from a burst of forwarded notifications, handled together.

A batch is a short random id stored on each of its drafts (`drafts.batch_id`). The summary
card's buttons carry it: "Save all" saves every draft of the batch that is still pending —
each one through the normal save path (permissions, archived spaces, FX snapshot, hints), in
its own savepoint, so one failing draft never blocks the others; "Review one by one" shows the
normal confirmation card of every pending draft.
"""

from __future__ import annotations

import secrets
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import DraftStatus
from app.domain.permissions import PermissionDeniedError
from app.logging import get_logger
from app.models import User
from app.repositories import DraftRepository
from app.services.drafts import DraftService, DraftView
from app.services.errors import DraftExpiredError, ServiceError
from app.services.fx import FxService
from app.services.transactions import TransactionService, TransactionView

BATCH_ID_BYTES: Final = 9  # → 12 URL-safe characters, fits a callback payload easily

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class SaveAllResult:
    saved: list[TransactionView] = field(default_factory=list)
    expired: int = 0
    failed: int = 0  # no permission, archived space, already handled...


def new_batch_id() -> str:
    return secrets.token_urlsafe(BATCH_ID_BYTES)


class ForwardBatchService:
    def __init__(self, session: AsyncSession, *, fx: FxService | None = None) -> None:
        self.session = session
        self.fx = fx
        self.repo = DraftRepository(session)
        self.drafts = DraftService(session, fx=fx)

    async def pending_views(self, user: User, draft_ids: Sequence[int]) -> list[DraftView]:
        """Views of the drafts that are still pending (in the given order)."""
        views = []
        for draft_id in draft_ids:
            try:
                views.append(await self.drafts.get_pending_view(user, draft_id))
            except (ServiceError, PermissionDeniedError):
                continue
        return views

    async def create_batch(self, user: User, draft_ids: Sequence[int]) -> str:
        batch_id = new_batch_id()
        await self.repo.set_batch(user.id, draft_ids, batch_id)
        await self.session.flush()
        return batch_id

    async def batch_views(self, user: User, batch_id: str) -> list[DraftView]:
        """Pending drafts of the batch (expired ones are marked expired on the way)."""
        drafts = await self.repo.list_batch(user.id, batch_id)
        return await self.pending_views(
            user, [d.id for d in drafts if d.status is DraftStatus.PENDING]
        )

    async def save_all(self, user: User, batch_id: str) -> SaveAllResult:
        transactions = TransactionService(self.session, fx=self.fx)
        saved: list[TransactionView] = []
        expired = failed = 0
        now = self.drafts.clock()
        # All rows locked up front, in id order: no double save, no deadlock with a second tap.
        for draft in await self.repo.list_batch(user.id, batch_id, lock=True):
            if draft.status is not DraftStatus.PENDING:
                continue
            if draft.expires_at <= now:  # outside the savepoint: the expiry must stick
                draft.status = DraftStatus.EXPIRED
                expired += 1
                continue
            try:
                async with self.session.begin_nested():
                    saved.append(await transactions.create_from_draft(user, draft.id))
            except DraftExpiredError:
                expired += 1
            except (ServiceError, PermissionDeniedError) as exc:
                log.info("forward_batch.save_failed", draft_id=draft.id, error=type(exc).__name__)
                failed += 1
        await self.session.flush()
        log.info(
            "forward_batch.saved",
            batch_id=batch_id,
            saved=len(saved),
            expired=expired,
            failed=failed,
        )
        return SaveAllResult(saved, expired, failed)
