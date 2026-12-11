"""Deterministic in-memory provider for tests and local development."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from app.ai.provider import LLMError
from app.ai.schemas import (
    ImageInput,
    LLMBankParseResult,
    LLMImageParseResult,
    LLMParseResult,
    LLMTransaction,
    ParseRequest,
)

Responder = Callable[[ParseRequest], LLMParseResult]
ImageResponder = Callable[[ParseRequest, ImageInput], LLMImageParseResult]
BankResponder = Callable[[ParseRequest], LLMBankParseResult]


class FakeProvider:
    """Returns scripted results (or raises) and records every request."""

    name = "fake"

    def __init__(
        self,
        result: LLMParseResult | Iterable[LLMTransaction] | Responder | None = None,
        *,
        image_result: LLMImageParseResult | ImageResponder | None = None,
        bank_result: LLMBankParseResult | BankResponder | None = None,
        error: Exception | None = None,
    ) -> None:
        self._result = result
        self._image_result = image_result
        self._bank_result = bank_result
        self._error = error
        self.requests: list[ParseRequest] = []
        self.images: list[ImageInput] = []

    async def parse_text(self, request: ParseRequest) -> LLMParseResult:
        self.requests.append(request)
        if self._error is not None:
            raise self._error
        if self._result is None:
            return LLMParseResult()
        if isinstance(self._result, LLMParseResult):
            return self._result
        if callable(self._result):
            return self._result(request)
        return LLMParseResult(transactions=list(self._result))

    async def parse_image(self, request: ParseRequest, image: ImageInput) -> LLMImageParseResult:
        self.requests.append(request)
        self.images.append(image)
        if self._error is not None:
            raise self._error
        if self._image_result is None:
            return LLMImageParseResult(is_payment=False)
        if isinstance(self._image_result, LLMImageParseResult):
            return self._image_result
        return self._image_result(request, image)

    async def parse_bank_message(self, request: ParseRequest) -> LLMBankParseResult:
        self.requests.append(request)
        if self._error is not None:
            raise self._error
        if self._bank_result is None:
            return LLMBankParseResult(is_transaction=False)
        if isinstance(self._bank_result, LLMBankParseResult):
            return self._bank_result
        return self._bank_result(request)

    @property
    def calls(self) -> int:
        return len(self.requests)


class FailingProvider(FakeProvider):
    def __init__(self, message: str = "boom") -> None:
        super().__init__(error=LLMError(message))
