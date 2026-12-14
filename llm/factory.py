"""Sozlamadagi nom bo'yicha provayderni yaratadi."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import anthropic
import openai

from llm.base import LLMProvider
from llm.claude import ClaudeProvider
from llm.gpt import OpenAIProvider

KEYS = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}


@asynccontextmanager
async def open_provider(name: str, model: str, api_key: str) -> AsyncIterator[LLMProvider]:
    if name == "openai":
        async with openai.AsyncOpenAI(api_key=api_key, timeout=90.0, max_retries=2) as client:
            yield OpenAIProvider(client, model)
    else:
        async with anthropic.AsyncAnthropic(api_key=api_key, timeout=90.0, max_retries=2) as client:
            yield ClaudeProvider(client, model)
