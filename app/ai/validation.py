"""Post-validation of raw LLM output: never trust what the model returns.

* amount must parse as a finite Decimal > 0 and fit the currency's minor unit (rounded half-up);
* currency must be in the allowed list;
* space_id must be one of the user's spaces, category_id one of the categories of that space
  with the same kind — otherwise the id is dropped (set to None, confidence 0), not guessed;
* occurred_at must be a valid local date/time, not in the future.

Invalid *transactions* (bad amount / currency) are dropped entirely and logged.
"""

from __future__ import annotations

import re
from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Final
from zoneinfo import ZoneInfo

from app.ai.schemas import (
    FieldConfidence,
    LineItem,
    LLMBankParseResult,
    LLMImageParseResult,
    LLMImageTransaction,
    LLMLineItem,
    LLMParseResult,
    LLMTransaction,
    ParsedTransaction,
    ParseRequest,
)
from app.domain.enums import TransactionKind
from app.domain.money import MAX_AMOUNT, quantize
from app.domain.privacy import clean_line
from app.logging import get_logger

log = get_logger(__name__)

# Local time of a record whose day is known but not its time.
DATE_ONLY_TIME: Final = time(12, 0)

MAX_TRANSACTIONS_PER_MESSAGE: Final = 10
MAX_TEXT_FIELD: Final = 128
MAX_LINE_ITEMS: Final = 50
MAX_ITEM_NAME: Final = 64
MAX_QUANTITY: Final = Decimal(100_000)


def _clean_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = clean_line(value)[:MAX_TEXT_FIELD]
    return cleaned or None


def _clamp(value: float) -> float:
    if value != value:  # NaN
        return 0.0
    return min(1.0, max(0.0, value))


_THOUSANDS: Final = re.compile(r"^\d{1,3}(,\d{3})+(\.\d+)?$")


def _parse_amount(raw: str, currency: str) -> Decimal | None:
    text = raw.strip().replace(" ", "").replace("\u00a0", "")
    if _THOUSANDS.match(text):
        text = text.replace(",", "")
    elif "," in text:
        if "." in text:
            return None
        text = text.replace(",", ".")
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    if not value.is_finite() or value <= 0 or value > MAX_AMOUNT:
        return None
    value = quantize(value, currency)
    return value if value > 0 else None


def _parse_occurred_at(raw: str | None, request: ParseRequest) -> datetime | None:
    if not raw:
        return None
    tz = ZoneInfo(request.timezone)
    try:
        if "T" in raw or " " in raw.strip():
            parsed = datetime.fromisoformat(raw.strip().replace(" ", "T"))
            local = parsed.astimezone(tz) if parsed.tzinfo else parsed.replace(tzinfo=tz)
        else:
            day = datetime.fromisoformat(raw.strip()).date()
            # A bare date: keep it on that day, at noon (unknown time of day).
            local = datetime.combine(day, DATE_ONLY_TIME, tzinfo=tz)
    except ValueError:
        return None
    if local.date() > request.today or local.date() < request.today - timedelta(days=5 * 366):
        return None
    return local


def validate_transaction(item: LLMTransaction, request: ParseRequest) -> ParsedTransaction | None:
    currency = item.currency.strip().upper()
    if currency not in request.allowed_currencies:
        log.info("llm.rejected", reason="currency", currency=currency[:8])
        return None
    amount = _parse_amount(item.amount, currency)
    if amount is None:
        log.info("llm.rejected", reason="amount")
        return None
    kind = TransactionKind(item.kind)
    conf = item.confidence

    space_ids = {s.id for s in request.spaces}
    space_id = item.space_id if item.space_id in space_ids else None
    space_conf = _clamp(conf.space) if space_id is not None else 0.0
    if item.space_id is not None and space_id is None:
        log.info("llm.dropped_id", field="space_id")

    category_space = (
        space_id if space_id is not None else (request.spaces[0].id if request.spaces else None)
    )
    category_id = None
    if item.category_id is not None:
        match = next(
            (
                c
                for c in request.categories
                if c.id == item.category_id and c.space_id == category_space and c.kind is kind
            ),
            None,
        )
        if match is None:
            log.info("llm.dropped_id", field="category_id")
        else:
            category_id = match.id
    occurred_at = _parse_occurred_at(item.occurred_at, request)

    return ParsedTransaction(
        kind=kind,
        amount=amount,
        currency=currency,
        merchant=_clean_text(item.merchant),
        note=_clean_text(item.note),
        occurred_at=occurred_at,
        category_id=category_id,
        space_id=space_id,
        confidence=FieldConfidence(
            amount=_clamp(conf.amount),
            currency=_clamp(conf.currency),
            kind=_clamp(conf.kind),
            merchant=_clamp(conf.merchant),
            category=_clamp(conf.category) if category_id is not None else 0.0,
            space=space_conf,
            occurred_at=_clamp(conf.occurred_at) if occurred_at is not None else 1.0,
        ),
        needs_clarification=item.needs_clarification,
    )


def validate_llm_result(result: LLMParseResult, request: ParseRequest) -> list[ParsedTransaction]:
    return [
        parsed
        for item in result.transactions[:MAX_TRANSACTIONS_PER_MESSAGE]
        if (parsed := validate_transaction(item, request)) is not None
    ]


# --------------------------------------------------------------------------- images
def _parse_quantity(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    try:
        value = Decimal(raw.strip().replace(",", "."))
    except InvalidOperation:
        return None
    if not value.is_finite() or value <= 0 or value > MAX_QUANTITY:
        return None
    return value.quantize(Decimal(1)) if value == value.to_integral() else value


def validate_items(items: list[LLMLineItem], currency: str) -> tuple[LineItem, ...]:
    """Receipt lines: a name is required; an unreadable quantity / amount becomes None."""
    result = []
    for item in items[:MAX_LINE_ITEMS]:
        name = _clean_text(item.name)
        if name is None:
            continue
        result.append(
            LineItem(
                name=name[:MAX_ITEM_NAME],
                quantity=_parse_quantity(item.quantity),
                amount=_parse_amount(item.amount, currency) if item.amount else None,
            )
        )
    return tuple(result)


def validate_image_transaction(
    item: LLMImageTransaction, request: ParseRequest
) -> ParsedTransaction | None:
    parsed = validate_transaction(item, request)
    if parsed is None or not item.items:
        return parsed
    return parsed.model_copy(update={"items": validate_items(item.items, parsed.currency)})


def validate_image_result(
    result: LLMImageParseResult, request: ParseRequest
) -> list[ParsedTransaction]:
    """Like :func:`validate_llm_result`; an image the model says is not a payment yields []."""
    if not result.is_payment:
        return []
    return [
        parsed
        for item in result.transactions[:MAX_TRANSACTIONS_PER_MESSAGE]
        if (parsed := validate_image_transaction(item, request)) is not None
    ]


# --------------------------------------------------------------------------- bank notifications
def validate_bank_result(
    result: LLMBankParseResult, request: ParseRequest
) -> list[ParsedTransaction]:
    """Like :func:`validate_llm_result`; a message that is not a completed money movement
    (OTP, declined, promotion...) yields []."""
    if not result.is_transaction:
        return []
    return validate_llm_result(LLMParseResult(transactions=result.transactions), request)
