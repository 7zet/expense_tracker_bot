"""GeminiProvider with the google-genai SDK mocked — no network."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from google.genai import errors as genai_errors
from google.genai import types

from app.ai.factory import create_llm_provider
from app.ai.gemini import GeminiProvider
from app.ai.provider import LLMBadResponseError, LLMError, LLMProvider
from app.ai.schemas import LLMParseResult
from app.config import DEFAULT_GEMINI_MODEL, Settings
from tests.unit.test_ai import make_request

GOOD = json.dumps(
    {
        "transactions": [
            {"kind": "expense", "amount": "45000", "currency": "UZS", "merchant": "Evos"}
        ]
    }
)


def response(text: str | None) -> SimpleNamespace:
    return SimpleNamespace(text=text)


def make_client(*effects: Any) -> MagicMock:
    client = MagicMock()
    client.aio.models.generate_content = AsyncMock(side_effect=list(effects))
    return client


def provider(client: MagicMock, **kwargs: Any) -> tuple[GeminiProvider, list[float]]:
    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    return (
        GeminiProvider(api_key="", model="gemini-test", client=client, sleep=fake_sleep, **kwargs),
        sleeps,
    )


def api_error(cls: type[genai_errors.APIError], code: int) -> genai_errors.APIError:
    return cls(code, {"error": {"code": code, "message": "x", "status": "S"}})


async def test_success_sends_schema_prompt_and_text() -> None:
    client = make_client(response(GOOD))
    gemini, sleeps = provider(client)

    result = await gemini.parse_text(make_request("evosda obed 45 ming"))

    assert isinstance(result, LLMParseResult)
    assert result.transactions[0].merchant == "Evos"
    assert sleeps == []
    kwargs = client.aio.models.generate_content.await_args.kwargs
    assert kwargs["model"] == "gemini-test"
    assert kwargs["contents"] == "evosda obed 45 ming"
    config: types.GenerateContentConfig = kwargs["config"]
    assert config.response_mime_type == "application/json"
    assert config.response_json_schema == LLMParseResult.model_json_schema()
    assert config.temperature == 0
    assert "Shaxsiy" in str(config.system_instruction)


@pytest.mark.parametrize(
    "transient",
    [
        api_error(genai_errors.ServerError, 503),
        api_error(genai_errors.ClientError, 429),
        TimeoutError(),
        httpx.ConnectError("down"),
    ],
)
async def test_retries_transient_errors_with_backoff(transient: Exception) -> None:
    client = make_client(transient, transient, response(GOOD))
    gemini, sleeps = provider(client, max_attempts=3, backoff_base_sec=1.0)

    result = await gemini.parse_text(make_request())

    assert len(result.transactions) == 1
    assert client.aio.models.generate_content.await_count == 3
    assert len(sleeps) == 2
    assert 0.5 <= sleeps[0] <= 1.0  # base * jitter
    assert 1.0 <= sleeps[1] <= 2.0  # exponential


async def test_gives_up_after_max_attempts() -> None:
    error = api_error(genai_errors.ServerError, 500)
    client = make_client(error, error, error)
    gemini, sleeps = provider(client, max_attempts=3)
    with pytest.raises(LLMError):
        await gemini.parse_text(make_request())
    assert client.aio.models.generate_content.await_count == 3
    assert len(sleeps) == 2


@pytest.mark.parametrize("code", [400, 401, 403, 404])
async def test_client_errors_are_not_retried(code: int) -> None:
    client = make_client(api_error(genai_errors.ClientError, code))
    gemini, sleeps = provider(client)
    with pytest.raises(LLMError):
        await gemini.parse_text(make_request())
    assert client.aio.models.generate_content.await_count == 1
    assert sleeps == []


@pytest.mark.parametrize("text", [None, "", "not json", '{"transactions": "nope"}'])
async def test_bad_responses(text: str | None) -> None:
    gemini, _ = provider(make_client(response(text)))
    with pytest.raises(LLMBadResponseError):
        await gemini.parse_text(make_request())


def test_backoff_is_capped() -> None:
    gemini, _ = provider(make_client(), backoff_base_sec=1.0, backoff_max_sec=4.0)
    assert all(gemini._backoff(n) <= 4.0 for n in range(1, 10))


def test_real_client_is_built_with_timeout_and_no_sdk_retries() -> None:
    gemini = GeminiProvider(api_key="test-key", model="m", timeout_sec=7.5)
    assert isinstance(gemini, LLMProvider)
    options = gemini._client._api_client._http_options
    assert options.timeout == 7500
    assert options.retry_options is not None
    assert options.retry_options.attempts == 1


def test_missing_key_without_client_is_an_error() -> None:
    with pytest.raises(ValueError, match="API key"):
        GeminiProvider(api_key="", model="m")


# ------------------------------------------------------------------------- factory
def _settings(monkeypatch: pytest.MonkeyPatch, **env: str) -> Settings:
    for name in ("GEMINI_API_KEY", "GEMINI_MODEL", "AI_FEATURES_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return Settings(_env_file=None)


def test_factory_without_key_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings(monkeypatch, GEMINI_API_KEY="", GEMINI_MODEL="")
    assert settings.gemini_model == DEFAULT_GEMINI_MODEL
    assert not settings.llm_configured
    assert create_llm_provider(settings) is None


def test_factory_with_ai_disabled_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings(monkeypatch, GEMINI_API_KEY="k", AI_FEATURES_ENABLED="false")
    assert create_llm_provider(settings) is None


def test_factory_builds_gemini(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings(monkeypatch, GEMINI_API_KEY="k", GEMINI_MODEL="gemini-3.8-flash")
    built = create_llm_provider(settings)
    assert isinstance(built, GeminiProvider)
    assert built.model == "gemini-3.8-flash"
