"""LLM provider interface. Gemini is the production implementation; tests use FakeProvider."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.ai.schemas import (
    ImageInput,
    LLMBankParseResult,
    LLMImageParseResult,
    LLMParseResult,
    ParseRequest,
)


class LLMError(Exception):
    """The provider failed (network, quota, bad response) after its own retries."""


class LLMBadResponseError(LLMError):
    """The model answered, but not with JSON that matches the schema."""


@runtime_checkable
class LLMProvider(Protocol):
    name: str

    async def parse_text(self, request: ParseRequest) -> LLMParseResult:
        """Extract transactions from free text. Raises :class:`LLMError` on failure."""
        ...

    async def parse_image(self, request: ParseRequest, image: ImageInput) -> LLMImageParseResult:
        """Extract transactions from an image; `request.text` is the caption (may be empty)."""
        ...

    async def parse_bank_message(self, request: ParseRequest) -> LLMBankParseResult:
        """Extract transactions from a forwarded bank / card notification (`request.text`,
        already sanitized: masked card numbers, no balance)."""
        ...
