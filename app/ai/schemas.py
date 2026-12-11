"""Pydantic schemas for AI parsing (CLAUDE.md §5).

Two layers:

* ``LLMParseResult`` / ``LLMTransaction`` — the *wire* schema sent to Gemini as the response JSON
  schema. Amounts travel as decimal **strings** (never JSON floats) and ids are plain ints.
  Nothing in it is trusted.
* ``ParsedTransaction`` — the validated, domain-facing result produced by
  :func:`app.ai.validation.validate_llm_result` (or by the deterministic fast path).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import Language, SpaceType, TransactionKind


# --------------------------------------------------------------------------- wire (untrusted)
class LLMConfidence(BaseModel):
    """Per-field confidence, 0..1."""

    amount: float = 1.0
    currency: float = 1.0
    kind: float = 1.0
    merchant: float = 1.0
    category: float = 1.0
    space: float = 1.0
    occurred_at: float = 1.0


class LLMTransaction(BaseModel):
    kind: Literal["expense", "income"] = Field(description="expense or income")
    amount: str = Field(
        description="Positive amount as a plain decimal string, multipliers applied: "
        "'45000', '3.50', '1500000'"
    )
    currency: str = Field(description="ISO 4217 code, e.g. UZS, USD, EUR, RUB")
    merchant: str | None = Field(default=None, description="Shop / place / payee, if any")
    note: str | None = Field(default=None, description="Short description of what it was")
    occurred_at: str | None = Field(
        default=None,
        description="Local date or date-time 'YYYY-MM-DD' / 'YYYY-MM-DDTHH:MM' if the user "
        "mentioned one, else null",
    )
    category_id: int | None = Field(default=None, description="id from the category list")
    space_id: int | None = Field(default=None, description="id from the space list")
    confidence: LLMConfidence = Field(default_factory=LLMConfidence)
    needs_clarification: bool = False


class LLMParseResult(BaseModel):
    transactions: list[LLMTransaction] = Field(
        default_factory=list, description="One item per transaction; empty if there is none"
    )


class LLMLineItem(BaseModel):
    """One position of a receipt (untrusted)."""

    name: str = Field(description="Item name as printed on the receipt")
    quantity: str | None = Field(
        default=None, description="Quantity as a plain decimal string ('2', '0.5'), or null"
    )
    amount: str | None = Field(
        default=None, description="Line total as a plain decimal string, or null if unreadable"
    )


class LLMImageTransaction(LLMTransaction):
    items: list[LLMLineItem] = Field(
        default_factory=list,
        description="Receipt line items, only for itemized receipts; otherwise empty",
    )


class LLMImageParseResult(BaseModel):
    is_payment: bool = Field(
        description="true if the image shows a payment, receipt, transfer or other money "
        "movement; false for anything else"
    )
    transactions: list[LLMImageTransaction] = Field(
        default_factory=list,
        description="One item per separate payment shown; empty if is_payment is false",
    )


class LLMBankParseResult(BaseModel):
    is_transaction: bool = Field(
        description="true only if the message reports a completed money movement (a payment, "
        "purchase, withdrawal, transfer or incoming payment); false for OTP codes, declined / "
        "failed / pending operations, balance-only messages, promotions and anything else"
    )
    transactions: list[LLMTransaction] = Field(
        default_factory=list,
        description="One item per completed money movement; empty if is_transaction is false",
    )


# --------------------------------------------------------------------------- request context
@dataclass(frozen=True, slots=True)
class SpaceContext:
    id: int
    name: str
    type: SpaceType
    base_currency: str
    description: str | None = None


@dataclass(frozen=True, slots=True)
class CategoryContext:
    id: int
    space_id: int
    name: str
    kind: TransactionKind


@dataclass(frozen=True, slots=True)
class ParseRequest:
    """Everything the LLM gets besides the text itself."""

    text: str
    today: date
    timezone: str
    language: Language
    default_currency: str
    spaces: tuple[SpaceContext, ...] = ()
    categories: tuple[CategoryContext, ...] = ()
    allowed_currencies: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class ImageInput:
    """An image to parse: raw bytes (kept in memory only) + its sniffed MIME type."""

    data: bytes
    mime_type: str

    def __repr__(self) -> str:  # never dump image bytes into logs / tracebacks
        return f"ImageInput(mime_type={self.mime_type!r}, size={len(self.data)})"


# --------------------------------------------------------------------------- validated
class LineItem(BaseModel):
    """A validated receipt line. Amount is in the transaction's currency."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1, max_length=64)
    quantity: Decimal | None = Field(default=None, gt=0)
    amount: Decimal | None = Field(default=None, gt=0)


class FieldConfidence(BaseModel):
    model_config = ConfigDict(frozen=True)

    amount: float = Field(default=1.0, ge=0, le=1)
    currency: float = Field(default=1.0, ge=0, le=1)
    kind: float = Field(default=1.0, ge=0, le=1)
    merchant: float = Field(default=1.0, ge=0, le=1)
    category: float = Field(default=1.0, ge=0, le=1)
    space: float = Field(default=1.0, ge=0, le=1)
    occurred_at: float = Field(default=1.0, ge=0, le=1)

    def overall(self) -> float:
        return min(self.amount, self.currency, self.kind)


class ParsedTransaction(BaseModel):
    """A transaction understood from user input, already validated against the user's data."""

    model_config = ConfigDict(frozen=True)

    kind: TransactionKind
    amount: Decimal = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    merchant: str | None = None
    note: str | None = None
    occurred_at: datetime | None = None  # aware; None = "now"
    category_id: int | None = None
    space_id: int | None = None
    confidence: FieldConfidence = Field(default_factory=FieldConfidence)
    needs_clarification: bool = False
    items: tuple[LineItem, ...] = ()  # receipt lines (photos only)
