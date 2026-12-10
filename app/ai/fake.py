"""Deterministic in-memory provider for tests and local development."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from app.ai.provider import LLMError
from app.ai.schemas import LLMParseResult, LLMTransaction, ParseRequest

Responder = Callable[[ParseRequest], LLMParseResult]


class FakeProvider:
    """Returns scripted results (or raises) and records every request."""

    name = "fake"

    def __init__(
        self,
        result: LLMParseResult | Iterable[LLMTransaction] | Responder | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self._result = result
        self._error = error
        self.requests: list[ParseRequest] = []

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

    @property
    def calls(self) -> int:
        return len(self.requests)


class FailingProvider(FakeProvider):
    def __init__(self, message: str = "boom") -> None:
        super().__init__(error=LLMError(message))
