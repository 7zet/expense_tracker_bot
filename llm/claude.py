"""Anthropic (Claude) adapteri."""

import base64
from typing import Any

import anthropic

from llm.base import (
    BROKEN,
    BUSY,
    KEY_BROKEN,
    NO_CREDITS,
    OFFLINE,
    Assistant,
    Image,
    LLMError,
    Message,
    ToolCall,
    ToolSpec,
    Turn,
    User,
)

MAX_TOKENS = 16_000
CACHE = {"type": "ephemeral"}
SEARCH = {"type": "tool_search_tool_bm25_20251119", "name": "tool_search_tool_bm25"}
STOPS = {"tool_use": "done", "end_turn": "done", "stop_sequence": "done", "pause_turn": "more", "refusal": "refusal"}


class ClaudeProvider:
    def __init__(self, client: Any, model: str, *, effort: str = "medium"):
        self._client, self._model, self._effort = client, model, effort

    async def complete(
        self, *, rules: str, context: str, tools: list[ToolSpec], messages: list[Message]
    ) -> Turn:
        try:
            response = await self._client.messages.create(
                model=self._model,
                max_tokens=MAX_TOKENS,
                # Birinchi blok tools bilan birga keshlanadi. Ikkinchisi o'zgaruvchan.
                system=[
                    {"type": "text", "text": rules + _hidden_note(tools), "cache_control": CACHE},
                    {"type": "text", "text": context},
                ],
                tools=_tools(tools),
                messages=[_message(m) for m in messages],
                output_config={"effort": self._effort},
                cache_control=CACHE,  # sikl ichida o'sib boruvchi suhbat uchun
            )
        except anthropic.APIError as error:
            raise LLMError(_error_text(error)) from error
        usage = response.usage
        return Turn(
            stop=STOPS.get(response.stop_reason, "length"),
            text="".join(b.text for b in response.content if b.type == "text").strip(),
            raw=response.content,
            calls=[ToolCall(b.id, b.name, b.input) for b in response.content if b.type == "tool_use"],
            usage=f"in={usage.input_tokens} cache_read={usage.cache_read_input_tokens} "
                  f"cache_write={usage.cache_creation_input_tokens} out={usage.output_tokens}",
        )


def _tools(tools: list[ToolSpec]) -> list[dict]:
    """Kechiktirilgan tool'lar keshlangan boshlanishga kirmaydi: model ularni qidirib topganda qo'shiladi."""
    result = []
    for tool in sorted(tools, key=lambda t: t.deferred):
        definition = {"name": tool.name, "description": tool.description, "input_schema": tool.schema}
        if tool.deferred:
            if SEARCH not in result:
                result.append(SEARCH)
            definition["defer_loading"] = True
        result.append(definition)
    return result


def _hidden_note(tools: list[ToolSpec]) -> str:
    """Busiz model ro'yxatda ko'rinmagan tool'ni qidirmay, "bunday vosita yo'q" deb javob beradi."""
    names = [t.name for t in tools if t.deferred]
    if not names:
        return ""
    return (
        "\n# Qo'shimcha tool'lar\n"
        f"Bular ham bor, lekin avval {SEARCH['name']} bilan topib yuklash kerak: {', '.join(names)}. "
        "Shularga oid ish so'ralsa, imkoniyat yo'q dema, qidirib top.\n"
    )


def _message(message: Message) -> dict:
    match message:
        case User(text, None):
            return {"role": "user", "content": text}
        case User(text, image):
            return {"role": "user", "content": [_image(image), {"type": "text", "text": text}]}
        case Assistant(text):
            return {"role": "assistant", "content": text}
        case Turn():
            # Thinking va qidiruv bloklari ham o'zgarishsiz qaytariladi
            return {"role": "assistant", "content": message.raw}
    return {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": r.id, "content": r.content, "is_error": r.failed} for r in message
    ]}


def _image(image: Image) -> dict:
    data = base64.standard_b64encode(image.data).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": image.media_type, "data": data}}


def _error_text(error: anthropic.APIError) -> str:
    if isinstance(error, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        return KEY_BROKEN
    if "credit balance" in str(error).lower():
        return NO_CREDITS
    if isinstance(error, anthropic.RateLimitError):
        return BUSY
    return OFFLINE if isinstance(error, anthropic.APIConnectionError) else BROKEN
