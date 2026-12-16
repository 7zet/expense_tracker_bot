"""AIParser: text or image → list of ParsedTransaction.

Text: deterministic fast path (no API call) → LLM (if configured, within the user's rate
limit) → post-validation. Images always need the LLM (vision) and share the same per-user rate
limit. The caller decides what to tell the user from `ParseOutcome.status`.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

from app.ai.provider import LLMError, LLMProvider
from app.ai.rate_limit import RateLimiter
from app.ai.schemas import (
    FieldConfidence,
    ImageInput,
    LLMImageParseResult,
    ParsedTransaction,
    ParseRequest,
)
from app.ai.validation import (
    DATE_ONLY_TIME,
    validate_bank_result,
    validate_image_result,
    validate_llm_result,
)
from app.domain.amount_parser import parse_simple_message
from app.domain.money import quantize
from app.logging import get_logger

log = get_logger(__name__)


class ParseStatus(StrEnum):
    OK = "ok"
    NOT_UNDERSTOOD = "not_understood"  # LLM found no valid transaction
    AI_UNAVAILABLE = "ai_unavailable"  # not a simple message and no LLM configured
    RATE_LIMITED = "rate_limited"
    AI_ERROR = "ai_error"  # provider failed after retries


@dataclass(frozen=True, slots=True)
class ParseOutcome:
    status: ParseStatus
    transactions: list[ParsedTransaction] = field(default_factory=list)
    used_llm: bool = False
    # What the vision model returned (images only) — stored as JSON in RawInput.
    raw_image_result: LLMImageParseResult | None = None


def fast_parse(request: ParseRequest) -> ParsedTransaction | None:
    """The deterministic path; None when the message is not a simple '<what> <amount>'."""
    result = parse_simple_message(request.text)
    if result is None:
        return None
    currency = result.currency or request.default_currency
    if request.allowed_currencies and currency not in request.allowed_currencies:
        return None
    amount = quantize(result.amount, currency)
    if amount <= 0:
        return None
    occurred_at = None  # = now
    if result.days_ago:
        day = request.today - timedelta(days=result.days_ago)
        occurred_at = datetime.combine(day, DATE_ONLY_TIME, tzinfo=ZoneInfo(request.timezone))
    return ParsedTransaction(
        kind=result.kind,
        amount=amount,
        currency=currency,
        merchant=result.description or None,
        occurred_at=occurred_at,
        confidence=FieldConfidence(category=0.0, space=0.0),
    )


class AIParser:
    def __init__(self, provider: LLMProvider | None, rate_limiter: RateLimiter | None) -> None:
        self.provider = provider
        self.rate_limiter = rate_limiter

    async def parse(self, request: ParseRequest, *, user_id: int) -> ParseOutcome:
        fast = fast_parse(request)
        if fast is not None:
            return ParseOutcome(ParseStatus.OK, [fast])
        if self.provider is None:
            return ParseOutcome(ParseStatus.AI_UNAVAILABLE)
        if self.rate_limiter is not None and not await self.rate_limiter.hit(user_id):
            log.info("llm.rate_limited", user_id=user_id)
            return ParseOutcome(ParseStatus.RATE_LIMITED)
        started = time.monotonic()
        try:
            raw = await self.provider.parse_text(request)
        except LLMError as exc:
            log.warning("llm.failed", provider=self.provider.name, error=str(exc))
            return ParseOutcome(ParseStatus.AI_ERROR, used_llm=True)
        transactions = validate_llm_result(raw, request)
        log.info(
            "llm.parsed",
            provider=self.provider.name,
            returned=len(raw.transactions),
            valid=len(transactions),
            ms=round((time.monotonic() - started) * 1000),
        )
        if not transactions:
            return ParseOutcome(ParseStatus.NOT_UNDERSTOOD, used_llm=True)
        return ParseOutcome(ParseStatus.OK, transactions, used_llm=True)

    async def parse_image(
        self, request: ParseRequest, image: ImageInput, *, user_id: int
    ) -> ParseOutcome:
        """Image (+ caption in `request.text`) → transactions. NOT_UNDERSTOOD = not a payment."""
        if self.provider is None:
            return ParseOutcome(ParseStatus.AI_UNAVAILABLE)
        if self.rate_limiter is not None and not await self.rate_limiter.hit(user_id):
            log.info("llm.rate_limited", user_id=user_id, input="image")
            return ParseOutcome(ParseStatus.RATE_LIMITED)
        started = time.monotonic()
        try:
            raw = await self.provider.parse_image(request, image)
        except LLMError as exc:
            log.warning("llm.failed", provider=self.provider.name, input="image", error=str(exc))
            return ParseOutcome(ParseStatus.AI_ERROR, used_llm=True)
        transactions = validate_image_result(raw, request)
        log.info(
            "llm.parsed_image",
            provider=self.provider.name,
            mime_type=image.mime_type,
            size=len(image.data),
            is_payment=raw.is_payment,
            returned=len(raw.transactions),
            valid=len(transactions),
            items=sum(len(t.items) for t in transactions),
            ms=round((time.monotonic() - started) * 1000),
        )
        if not transactions:
            return ParseOutcome(ParseStatus.NOT_UNDERSTOOD, used_llm=True, raw_image_result=raw)
        return ParseOutcome(ParseStatus.OK, transactions, used_llm=True, raw_image_result=raw)

    async def parse_bank_message(self, request: ParseRequest, *, user_id: int) -> ParseOutcome:
        """Forwarded notification (sanitized `request.text`) → transactions via the LLM.

        No fast path: a notification is never a simple "<what> <amount>" message, and its
        balance / card fragments could fool the deterministic parser. Shares the per-user
        LLM rate limit with text and photos. NOT_UNDERSTOOD = no completed money movement.
        """
        if self.provider is None:
            return ParseOutcome(ParseStatus.AI_UNAVAILABLE)
        if self.rate_limiter is not None and not await self.rate_limiter.hit(user_id):
            log.info("llm.rate_limited", user_id=user_id, input="bank")
            return ParseOutcome(ParseStatus.RATE_LIMITED)
        started = time.monotonic()
        try:
            raw = await self.provider.parse_bank_message(request)
        except LLMError as exc:
            log.warning("llm.failed", provider=self.provider.name, input="bank", error=str(exc))
            return ParseOutcome(ParseStatus.AI_ERROR, used_llm=True)
        transactions = validate_bank_result(raw, request)
        log.info(
            "llm.parsed_bank",
            provider=self.provider.name,
            is_transaction=raw.is_transaction,
            returned=len(raw.transactions),
            valid=len(transactions),
            ms=round((time.monotonic() - started) * 1000),
        )
        if not transactions:
            return ParseOutcome(ParseStatus.NOT_UNDERSTOOD, used_llm=True)
        return ParseOutcome(ParseStatus.OK, transactions, used_llm=True)
