"""OpenAI adapterlari: suhbat (Responses API) va embedding."""

import base64
import json
from typing import Any

import openai

from llm.base import (
    BROKEN,
    BUSY,
    KEY_BROKEN,
    NO_CREDITS,
    OFFLINE,
    Assistant,
    LLMError,
    Message,
    ToolCall,
    ToolSpec,
    Turn,
    User,
)

MAX_TOKENS = 16_000


class OpenAIProvider:
    """Model "reasoning" ni qo'llashi kerak. Kechiktirilgan tool'lar ham birdan yuboriladi."""

    def __init__(self, client: Any, model: str, *, effort: str = "medium"):
        self._client, self._model, self._effort = client, model, effort

    async def complete(
        self, *, rules: str, context: str, tools: list[ToolSpec], messages: list[Message]
    ) -> Turn:
        items: list[Any] = [{"role": "developer", "content": context}]
        for message in messages:
            items += _items(message)
        try:
            response = await self._client.responses.create(
                model=self._model,
                instructions=rules,
                input=items,
                tools=[
                    {"type": "function", "name": t.name, "description": t.description, "parameters": t.schema,
                     "strict": False}  # strict ixtiyoriy maydonlarga ruxsat bermaydi, tekshiruv agentda
                    for t in tools
                ],
                reasoning={"effort": self._effort},
                max_output_tokens=MAX_TOKENS,
                store=False,  # suhbat OpenAI'da saqlanmaydi, shuning uchun fikrlash shifrlangan holda qaytariladi
                include=["reasoning.encrypted_content"],
            )
        except openai.APIError as error:
            raise LLMError(error_text(error)) from error
        if response.status == "failed":
            raise LLMError(BROKEN)
        parts = [p for item in response.output if item.type == "message" for p in item.content]
        stop = "refusal" if any(p.type == "refusal" for p in parts) else "done"
        if response.status == "incomplete":
            reason = response.incomplete_details and response.incomplete_details.reason
            stop = "refusal" if reason == "content_filter" else "length"
        usage = response.usage
        return Turn(
            stop=stop,
            text="".join(p.text for p in parts if p.type == "output_text").strip(),
            raw=response.output,
            calls=[ToolCall(i.call_id, i.name, _arguments(i.arguments))
                   for i in response.output if i.type == "function_call"],
            usage=usage and f"in={usage.input_tokens} cache_read={usage.input_tokens_details.cached_tokens} "
                            f"out={usage.output_tokens}" or "",
        )


def _arguments(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return text  # sxema tekshiruvi xatoni modelga qaytaradi


def _items(message: Message) -> list[Any]:
    match message:
        case User(text, None):
            return [{"role": "user", "content": text}]
        case User(text, image):
            url = f"data:{image.media_type};base64,{base64.standard_b64encode(image.data).decode()}"
            return [{"role": "user", "content": [
                {"type": "input_image", "image_url": url, "detail": "auto"}, {"type": "input_text", "text": text},
            ]}]
        case Assistant(text):
            return [{"role": "assistant", "content": text}]
        case Turn():
            return list(message.raw)
    return [
        {"type": "function_call_output", "call_id": r.id, "output": ("XATO: " if r.failed else "") + r.content}
        for r in message
    ]


def no_credits(error: openai.APIError) -> bool:
    """429 ikki xil: so'rov ko'p (kutish yordam beradi) yoki pul tugagan (yordam bermaydi)."""
    return error.code == "insufficient_quota" or "no credits" in str(error).lower()


def error_text(error: openai.APIError) -> str:
    if isinstance(error, openai.AuthenticationError | openai.PermissionDeniedError):
        return KEY_BROKEN
    if isinstance(error, openai.RateLimitError):
        return NO_CREDITS if no_credits(error) else BUSY
    return OFFLINE if isinstance(error, openai.APIConnectionError) else BROKEN


class OpenAIEmbedder:
    def __init__(self, client: Any, model: str, dimensions: int):
        self._client, self._model, self._dimensions = client, model, dimensions

    async def embed(self, texts: list[str]) -> list[list[float]]:
        try:
            result = await self._client.embeddings.create(
                model=self._model, input=texts, dimensions=self._dimensions, encoding_format="float"
            )
        except openai.APIError as error:
            raise LLMError(error_text(error)) from error
        return [row.embedding for row in sorted(result.data, key=lambda r: r.index)]
