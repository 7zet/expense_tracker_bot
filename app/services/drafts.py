"""Draft use-cases: create from a ParsedTransaction, edit, cancel, expire.

A draft belongs to the user who sent the input. Every space change is checked against the
permission matrix: a draft can only target a space where the user may add records.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Final
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.schemas import FieldConfidence, LineItem, ParsedTransaction
from app.config import get_settings
from app.domain.amount_parser import parse_amount
from app.domain.enums import DraftStatus, Role, Source, TransactionKind
from app.domain.fx import fx_day
from app.domain.money import quantize, to_minor
from app.domain.periods import parse_user_date
from app.domain.permissions import Action, ensure_allowed, is_allowed
from app.domain.privacy import clean_line
from app.models import Category, Draft, RawInput, Space, User
from app.repositories import CategoryRepository, DraftRepository, RawInputRepository
from app.services.errors import (
    DraftClosedError,
    DraftExpiredError,
    InvalidInputError,
    NotFoundError,
    SpaceArchivedError,
)
from app.services.fx import Conversion, FxRateUnavailableError, FxService
from app.services.spaces import SpaceService, SpaceView

NOTE_MAX_LENGTH: Final = 256
CLEAR_WORDS: Final = frozenset({"-", "—"})

Clock = Callable[[], datetime]


def utcnow() -> datetime:
    return datetime.now(UTC)


def user_tz(user: User) -> ZoneInfo:
    try:
        return ZoneInfo(user.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(get_settings().default_timezone)


class DraftPayload(BaseModel):
    """What is stored in `drafts.payload` (JSONB). Amount as a Decimal string, never float."""

    kind: TransactionKind
    amount: Decimal = Field(gt=0)
    currency: str
    merchant: str | None = None
    note: str | None = None
    occurred_at: datetime
    space_id: int
    category_id: int | None = None
    confidence: FieldConfidence = Field(default_factory=FieldConfidence)
    needs_clarification: bool = False
    transcript: str | None = None  # voice only (Phase 6)
    items: list[LineItem] = Field(default_factory=list)  # receipt lines (photos only)


@dataclass(frozen=True, slots=True)
class DraftView:
    """Everything needed to render a confirmation card."""

    draft: Draft
    payload: DraftPayload
    space: Space
    category: Category | None
    # Preview in the space's base currency (None: same currency, or no rate known yet).
    conversion: Conversion | None = None

    @property
    def id(self) -> int:
        return self.draft.id


def writable(views: list[SpaceView]) -> list[SpaceView]:
    return [
        v
        for v in views
        if not v.space.is_archived and is_allowed(v.role, Action.ADD_RECORD, v.space.type)
    ]


class DraftService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        ttl: timedelta | None = None,
        clock: Clock = utcnow,
        fx: FxService | None = None,
    ) -> None:
        self.session = session
        self.fx = fx
        self.drafts = DraftRepository(session)
        self.raw_inputs = RawInputRepository(session)
        self.categories = CategoryRepository(session)
        self.spaces = SpaceService(session)
        self.ttl = ttl or timedelta(hours=get_settings().draft_ttl_hours)
        self.clock = clock

    # ------------------------------------------------------------------ helpers
    async def writable_spaces(self, user: User) -> list[SpaceView]:
        """Spaces where the user may add records (the "📂 Space" button lists only these)."""
        return writable(await self.spaces.list_for_user(user))

    async def writable_space(self, user: User, space_id: int) -> tuple[Space, Role]:
        space, role = await self.spaces.get_for_member(user, space_id)
        ensure_allowed(role, Action.ADD_RECORD, space.type)
        if space.is_archived:
            raise SpaceArchivedError(f"space {space_id} is archived")
        return space, role

    async def category_in_space(
        self, category_id: int | None, space_id: int, kind: TransactionKind | None = None
    ) -> Category | None:
        """The category if it is usable in `space_id`; else the same-named one there; else None."""
        if category_id is None:
            return None
        category = await self.categories.get(category_id)
        if category is None or category.archived_at is not None:
            return None
        if category.space_id == space_id and (kind is None or category.kind is kind):
            return category
        # Category ids are per space: map "Transport" in space A to "Transport" in space B.
        for candidate in await self.categories.list_for_space(space_id, kind=category.kind):
            if candidate.name_en == category.name_en and (kind is None or candidate.kind is kind):
                return candidate
        return None

    def _load(self, draft: Draft) -> DraftPayload:
        return DraftPayload.model_validate(draft.payload)

    def _store(self, draft: Draft, payload: DraftPayload) -> None:
        draft.payload = payload.model_dump(mode="json")

    async def _conversion(self, payload: DraftPayload, space: Space) -> Conversion | None:
        if self.fx is None or payload.currency == space.base_currency:
            return None
        try:
            return await self.fx.convert(
                to_minor(payload.amount, payload.currency),
                payload.currency,
                space.base_currency,
                fx_day(payload.occurred_at),
            )
        except FxRateUnavailableError:
            return None

    async def _view(self, draft: Draft, payload: DraftPayload) -> DraftView:
        space = await self.spaces.spaces.get(payload.space_id)
        if space is None:  # pragma: no cover - FK cascade deletes drafts' spaces only with data
            raise NotFoundError(f"space {payload.space_id} vanished")
        category = await self.categories.get(payload.category_id) if payload.category_id else None
        return DraftView(
            draft=draft,
            payload=payload,
            space=space,
            category=category,
            conversion=await self._conversion(payload, space),
        )

    async def _get_own(self, user: User, draft_id: int, *, lock: bool = False) -> Draft:
        draft = await self.drafts.get(draft_id, lock=lock)
        if draft is None or draft.user_id != user.id:
            raise NotFoundError(f"draft {draft_id} not found")
        return draft

    async def _get_pending(self, user: User, draft_id: int) -> tuple[Draft, DraftPayload]:
        # Locked until the transaction ends: without it two concurrent "Save" taps both see a
        # pending draft and create two records.
        draft = await self._get_own(user, draft_id, lock=True)
        if draft.status is DraftStatus.PENDING and draft.expires_at <= self.clock():
            draft.status = DraftStatus.EXPIRED
            await self.session.flush()
        if draft.status is DraftStatus.EXPIRED:
            raise DraftExpiredError(f"draft {draft_id} expired")
        if draft.status is not DraftStatus.PENDING:
            raise DraftClosedError(f"draft {draft_id} is {draft.status}")
        return draft, self._load(draft)

    # ------------------------------------------------------------------ create / read
    async def record_raw_input(
        self,
        user: User,
        source: Source,
        text: str | None,
        *,
        stt_model: str | None = None,
        stt_avg_logprob: float | None = None,
    ) -> RawInput:
        """`text`: the message / transcript, or (photos) the JSON the vision model extracted.
        Voice also keeps which STT model produced the transcript and its avg log-probability."""
        return await self.raw_inputs.add(
            RawInput(
                user_id=user.id,
                source=source,
                text=text,
                stt_model=stt_model,
                stt_avg_logprob=stt_avg_logprob,
            )
        )

    async def create(
        self,
        user: User,
        parsed: ParsedTransaction,
        *,
        space_id: int,
        source: Source,
        raw_input_id: int | None = None,
        transcript: str | None = None,
    ) -> DraftView:
        await self.writable_space(user, space_id)
        category = await self.category_in_space(parsed.category_id, space_id, parsed.kind)
        confidence = parsed.confidence
        if category is None and confidence.category:
            confidence = confidence.model_copy(update={"category": 0.0})
        payload = DraftPayload(
            kind=parsed.kind,
            amount=quantize(parsed.amount, parsed.currency),
            currency=parsed.currency,
            merchant=parsed.merchant,
            note=parsed.note,
            occurred_at=(parsed.occurred_at or self.clock()).astimezone(UTC),
            space_id=space_id,
            category_id=category.id if category else None,
            confidence=confidence,
            needs_clarification=parsed.needs_clarification,
            transcript=transcript,
            items=list(parsed.items),
        )
        draft = Draft(
            user_id=user.id,
            payload=payload.model_dump(mode="json"),
            source=source,
            raw_input_id=raw_input_id,
            status=DraftStatus.PENDING,
            expires_at=self.clock() + self.ttl,
        )
        await self.drafts.add(draft)
        space = await self._space(space_id)
        return DraftView(
            draft=draft,
            payload=payload,
            space=space,
            category=category,
            conversion=await self._conversion(payload, space),
        )

    async def _space(self, space_id: int) -> Space:
        space = await self.spaces.spaces.get(space_id)
        if space is None:  # pragma: no cover
            raise NotFoundError(f"space {space_id} not found")
        return space

    async def get_view(self, user: User, draft_id: int) -> DraftView:
        draft = await self._get_own(user, draft_id)
        return await self._view(draft, self._load(draft))

    async def get_pending_view(self, user: User, draft_id: int) -> DraftView:
        draft, payload = await self._get_pending(user, draft_id)
        return await self._view(draft, payload)

    async def attach_message(self, draft: Draft, *, chat_id: int, message_id: int) -> None:
        draft.chat_id = chat_id
        draft.message_id = message_id
        await self.session.flush()

    async def categories_for(self, user: User, draft_id: int) -> list[Category]:
        """Categories of the draft's space, the draft's kind first."""
        _draft, payload = await self._get_pending(user, draft_id)
        items = await self.categories.list_for_space(payload.space_id)
        return sorted(items, key=lambda c: (c.kind is not payload.kind, c.id))

    # ------------------------------------------------------------------ edit
    async def _update(self, draft: Draft, payload: DraftPayload) -> DraftView:
        self._store(draft, payload)
        await self.session.flush()
        return await self._view(draft, payload)

    async def set_space(self, user: User, draft_id: int, space_id: int) -> DraftView:
        draft, payload = await self._get_pending(user, draft_id)
        await self.writable_space(user, space_id)
        category = await self.category_in_space(payload.category_id, space_id)
        confidence = payload.confidence.model_copy(update={"space": 1.0})
        return await self._update(
            draft,
            payload.model_copy(
                update={
                    "space_id": space_id,
                    "category_id": category.id if category else None,
                    "confidence": confidence,
                }
            ),
        )

    async def set_category(self, user: User, draft_id: int, category_id: int) -> DraftView:
        draft, payload = await self._get_pending(user, draft_id)
        category = await self.categories.get(category_id)
        if (
            category is None
            or category.space_id != payload.space_id
            or category.archived_at is not None
        ):
            raise NotFoundError(f"category {category_id} not in space {payload.space_id}")
        confidence = payload.confidence.model_copy(update={"category": 1.0, "kind": 1.0})
        return await self._update(
            draft,
            payload.model_copy(
                update={"category_id": category.id, "kind": category.kind, "confidence": confidence}
            ),
        )

    async def set_amount(self, user: User, draft_id: int, text: str) -> DraftView:
        draft, payload = await self._get_pending(user, draft_id)
        amount, currency = parse_amount_input(text, payload.currency)
        confidence = payload.confidence.model_copy(update={"amount": 1.0, "currency": 1.0})
        return await self._update(
            draft,
            payload.model_copy(
                update={"amount": amount, "currency": currency, "confidence": confidence}
            ),
        )

    async def set_note(self, user: User, draft_id: int, text: str) -> DraftView:
        draft, payload = await self._get_pending(user, draft_id)
        return await self._update(draft, payload.model_copy(update={"note": clean_note(text)}))

    async def set_date(self, user: User, draft_id: int, text: str) -> DraftView:
        draft, payload = await self._get_pending(user, draft_id)
        occurred = move_to_date(payload.occurred_at, text, user_tz(user), self.clock())
        confidence = payload.confidence.model_copy(update={"occurred_at": 1.0})
        return await self._update(
            draft, payload.model_copy(update={"occurred_at": occurred, "confidence": confidence})
        )

    async def cancel(self, user: User, draft_id: int) -> DraftView:
        draft, payload = await self._get_pending(user, draft_id)
        draft.status = DraftStatus.CANCELLED
        await self.session.flush()
        return await self._view(draft, payload)

    async def expire_stale(self) -> int:
        """Mark pending drafts past their TTL as expired (arq cron). Returns the count."""
        return await self.drafts.expire_pending(self.clock())


# ---------------------------------------------------------------------- shared edit helpers
def parse_amount_input(text: str, current_currency: str) -> tuple[Decimal, str]:
    """'25k' / '3.5$' / '45 000' → (amount, currency). Raises InvalidInputError."""
    parsed = parse_amount(text)
    if parsed is None:
        raise InvalidInputError("amount")
    currency = parsed.currency or current_currency
    amount = quantize(parsed.amount, currency)
    if amount <= 0:
        raise InvalidInputError("amount")
    return amount, currency


def clean_note(text: str) -> str | None:
    note = clean_line(text)
    if not note or note in CLEAR_WORDS:
        return None
    return note[:NOTE_MAX_LENGTH]


def move_to_date(occurred_at: datetime, text: str, tz: ZoneInfo, now: datetime) -> datetime:
    """Keep the local time of day, change the local date. Raises InvalidInputError."""
    local = occurred_at.astimezone(tz)
    day = parse_user_date(text, now.astimezone(tz).date())
    if day is None:
        raise InvalidInputError("date")
    moved = local.replace(year=day.year, month=day.month, day=day.day)
    return min(moved, now).astimezone(UTC)
