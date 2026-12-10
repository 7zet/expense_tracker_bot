"""Google Gemini provider (official `google-genai` SDK, structured JSON output).

* Async client (`client.aio.models.generate_content`).
* Response JSON schema = :class:`LLMParseResult` (amounts as strings, no floats).
* Timeout per attempt (SDK `HttpOptions.timeout`, plus an asyncio guard) and our own retries with
  exponential backoff + jitter for transient errors (429, 5xx, timeouts, network). The SDK's
  built-in retries are disabled so attempts are not multiplied.
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable
from typing import Any, Final

import httpx
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import ValidationError

from app.ai.context import render_parse_text_prompt
from app.ai.provider import LLMBadResponseError, LLMError
from app.ai.schemas import LLMParseResult, ParseRequest
from app.logging import get_logger

log = get_logger(__name__)

RETRYABLE_STATUS: Final = frozenset({408, 429, 500, 502, 503, 504})

Sleep = Callable[[float], Awaitable[None]]


def _is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, genai_errors.APIError):
        return exc.code in RETRYABLE_STATUS
    return isinstance(exc, TimeoutError | httpx.TransportError)


class GeminiProvider:
    name = "gemini"

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        timeout_sec: float = 20.0,
        max_attempts: int = 3,
        backoff_base_sec: float = 0.5,
        backoff_max_sec: float = 8.0,
        client: Any | None = None,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        if not api_key and client is None:
            raise ValueError("GeminiProvider needs an API key")
        self.model = model
        self.timeout_sec = timeout_sec
        self.max_attempts = max_attempts
        self.backoff_base_sec = backoff_base_sec
        self.backoff_max_sec = backoff_max_sec
        self._sleep = sleep
        self._client = client or genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=int(timeout_sec * 1000),
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )

    def _config(self, request: ParseRequest) -> types.GenerateContentConfig:
        return types.GenerateContentConfig(
            system_instruction=render_parse_text_prompt(request),
            response_mime_type="application/json",
            response_json_schema=LLMParseResult.model_json_schema(),
            temperature=0,
        )

    def _backoff(self, attempt: int) -> float:
        delay: float = min(self.backoff_max_sec, self.backoff_base_sec * 2 ** (attempt - 1))
        return delay * (0.5 + random.random() / 2)  # noqa: S311 - jitter, not crypto

    async def parse_text(self, request: ParseRequest) -> LLMParseResult:
        config = self._config(request)
        last_error: BaseException | None = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                response = await asyncio.wait_for(
                    self._client.aio.models.generate_content(
                        model=self.model, contents=request.text, config=config
                    ),
                    timeout=self.timeout_sec + 1,
                )
            except Exception as exc:
                last_error = exc
                retry = _is_retryable(exc) and attempt < self.max_attempts
                log.warning(
                    "gemini.call_failed",
                    attempt=attempt,
                    error=type(exc).__name__,
                    code=getattr(exc, "code", None),
                    retry=retry,
                )
                if not retry:
                    break
                await self._sleep(self._backoff(attempt))
                continue
            return self._parse_response(response)
        raise LLMError(f"gemini request failed: {type(last_error).__name__}") from last_error

    @staticmethod
    def _parse_response(response: Any) -> LLMParseResult:
        text = getattr(response, "text", None)
        if not text:
            raise LLMBadResponseError("empty response")
        try:
            return LLMParseResult.model_validate_json(text)
        except ValidationError as exc:
            raise LLMBadResponseError("response does not match the schema") from exc
