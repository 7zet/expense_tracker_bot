"""Forwarded bank / card notification → drafts.

Pipeline, per forwarded message:

1. **sanitize** — card numbers masked to ``****1234``, balance fragments removed
   (:mod:`app.bank_parsers.sanitize`). Only the sanitized text is ever stored, parsed, hashed
   or sent to the LLM;
2. **duplicate guard** — sha256(user id + normalized sanitized text); an earlier forward whose
   draft is still pending, or whose record is saved and not deleted, makes this one a
   duplicate (no parsing, no LLM call). Cancelled / expired drafts and deleted records don't
   count, so the user can forward the notification again. Undo re-opens the earlier draft
   (pending again), so a forward right after an undo points at that card instead of creating
   a second one;
3. **registered parsers** (first match wins) → else the **LLM fallback** (same per-user rate
   limit as text and photos);
4. space suggestion + drafts with ``source=bank_forward`` (shared with text input). When the
   result has no date, the forward origin's date (when the bank sent the message) is used.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final
from zoneinfo import ZoneInfo

from app.ai.parser import ParseStatus
from app.ai.schemas import FieldConfidence, ParsedTransaction
from app.bank_parsers import (
    BankParserRegistry,
    BankTransaction,
    ForwardOrigin,
    notification_hash,
    sanitize_bank_text,
)
from app.domain.enums import DraftStatus, Source
from app.domain.money import MAX_AMOUNT, SUPPORTED_CURRENCIES, quantize
from app.domain.privacy import clean_line
from app.logging import get_logger
from app.models import Draft, User
from app.repositories import DraftRepository, TransactionRepository
from app.services.drafts import DraftView, user_tz
from app.services.errors import NoWritableSpaceError
from app.services.text_input import TextInputService, ordered_spaces

MAX_FORWARD_LENGTH: Final = 2000
MAX_MERCHANT: Final = 128
# A timestamp this far in the future is a parsing error, not a clock skew.
FUTURE_TOLERANCE: Final = timedelta(minutes=5)

log = get_logger(__name__)


class ForwardStatus(StrEnum):
    OK = "ok"
    NOT_UNDERSTOOD = "not_understood"  # no completed money movement in the message
    AI_UNAVAILABLE = "ai_unavailable"  # no parser matched and no LLM configured
    RATE_LIMITED = "rate_limited"
    AI_ERROR = "ai_error"
    EMPTY = "empty"  # nothing left after sanitizing
    DUPLICATE_PENDING = "duplicate_pending"  # its card is still waiting for confirmation
    DUPLICATE_SAVED = "duplicate_saved"  # already saved as a record


@dataclass(frozen=True, slots=True)
class ForwardResult:
    status: ForwardStatus
    drafts: list[DraftView] = field(default_factory=list)
    parser: str | None = None  # the registered parser that matched (None: LLM / nothing)
    duplicate_of: Draft | None = None


def _clean(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    cleaned = clean_line(value)[:limit]
    return cleaned or None


def bank_to_parsed(
    item: BankTransaction, *, tz: ZoneInfo, now: datetime
) -> ParsedTransaction | None:
    """Validate a parser result like LLM output: allowed currency, amount > 0 at the
    currency's precision, no future date. Category and space are left to the suggestion step."""
    currency = item.currency.strip().upper()
    if currency not in SUPPORTED_CURRENCIES:
        log.info("bank_parser.rejected", reason="currency", currency=currency[:8])
        return None
    # The maximum first: `quantize` raises on numbers beyond Decimal's precision.
    amount = quantize(item.amount, currency) if item.amount <= MAX_AMOUNT else None
    if amount is None or amount <= 0:
        log.info("bank_parser.rejected", reason="amount")
        return None
    occurred = item.occurred_at
    if occurred is not None:
        occurred = occurred if occurred.tzinfo else occurred.replace(tzinfo=tz)
        if occurred > now + FUTURE_TOLERANCE:
            occurred = None
    return ParsedTransaction(
        kind=item.kind,
        amount=amount,
        currency=currency,
        merchant=_clean(item.merchant, MAX_MERCHANT),
        occurred_at=occurred,
        confidence=FieldConfidence(category=0.0, space=0.0),
    )


def with_origin_date(
    parsed: ParsedTransaction, origin: ForwardOrigin | None, now: datetime
) -> ParsedTransaction:
    """No date in the text → when the original notification was sent."""
    if parsed.occurred_at is not None or origin is None or origin.date is None:
        return parsed
    if origin.date > now + FUTURE_TOLERANCE:
        return parsed
    return parsed.model_copy(update={"occurred_at": min(origin.date, now)})


class BankInputService(TextInputService):
    async def _find_duplicate(
        self, user: User, dedup_hash: str
    ) -> tuple[ForwardStatus, Draft] | None:
        """(DUPLICATE_*, earlier draft), or None — see the module docstring for the rules."""
        repo = DraftRepository(self.session)
        transactions = TransactionRepository(self.session)
        now = self.drafts.clock()
        for draft in await repo.find_by_dedup_hash(user.id, dedup_hash):
            if draft.status is DraftStatus.PENDING and draft.expires_at > now:
                return ForwardStatus.DUPLICATE_PENDING, draft
            if draft.status is DraftStatus.SAVED and draft.transaction_id is not None:
                transaction = await transactions.get(draft.transaction_id)
                if transaction is not None and not transaction.is_deleted:
                    return ForwardStatus.DUPLICATE_SAVED, draft
        return None

    async def handle_forward(
        self,
        user: User,
        text: str,
        origin: ForwardOrigin | None,
        registry: BankParserRegistry,
    ) -> ForwardResult:
        sanitized = sanitize_bank_text(text)[:MAX_FORWARD_LENGTH]
        if not sanitized:
            return ForwardResult(ForwardStatus.EMPTY)
        writable = await self.drafts.writable_spaces(user)
        if not writable:
            raise NoWritableSpaceError(f"user {user.id} cannot add records anywhere")
        writable_ids = [v.space.id for v in writable]

        dedup_hash = notification_hash(user.id, sanitized)
        await DraftRepository(self.session).lock_dedup_hash(dedup_hash)
        if (duplicate := await self._find_duplicate(user, dedup_hash)) is not None:
            status, earlier = duplicate
            log.info("forward.duplicate", user_id=user.id, status=status.value, draft_id=earlier.id)
            return ForwardResult(status, duplicate_of=earlier)

        now = self.drafts.clock()
        tz = user_tz(user)
        match = registry.dispatch(sanitized, origin)
        parser_name: str | None = None
        used_llm = False
        if match is not None:
            parser_name = match.parser
            transactions = [
                parsed
                for item in match.transactions
                if (parsed := bank_to_parsed(item, tz=tz, now=now)) is not None
            ]
        else:
            if self.parser.provider is None:
                return ForwardResult(ForwardStatus.AI_UNAVAILABLE)
            active = user.active_space_id if user.active_space_id in writable_ids else None
            request = await self.build_request(
                user, sanitized, ordered_spaces(writable, active or writable_ids[0])
            )
            outcome = await self.parser.parse_bank_message(request, user_id=user.id)
            if outcome.status not in (ParseStatus.OK, ParseStatus.NOT_UNDERSTOOD):
                return ForwardResult(ForwardStatus(outcome.status.value))
            transactions = outcome.transactions
            used_llm = True

        raw = await self.drafts.record_raw_input(user, Source.BANK_FORWARD, sanitized)
        log.info(
            "forward.parsed",
            user_id=user.id,
            origin=origin.type.value if origin is not None else None,
            parser=parser_name,
            llm=used_llm,
            count=len(transactions),
        )
        if not transactions:
            return ForwardResult(ForwardStatus.NOT_UNDERSTOOD, parser=parser_name)

        active = user.active_space_id if user.active_space_id in writable_ids else None
        drafts = await self.create_drafts(
            user,
            [with_origin_date(t, origin, now) for t in transactions],
            explicit_space=None,
            writable_ids=writable_ids,
            active=active,
            source=Source.BANK_FORWARD,
            raw_input_id=raw.id,
            used_llm=used_llm,
        )
        for view in drafts:
            view.draft.dedup_hash = dedup_hash
        await self.session.flush()
        return ForwardResult(ForwardStatus.OK, drafts, parser=parser_name)
