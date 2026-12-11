"""Renders a ParseRequest into the system prompt."""

from __future__ import annotations

import json
from typing import Final

from app.ai.prompts import load_prompt
from app.ai.schemas import ParseRequest

PARSE_TEXT_PROMPT: Final = "parse_text.v2"
PARSE_IMAGE_PROMPT: Final = "parse_image.v1"
PARSE_BANK_PROMPT: Final = "parse_bank_message.v1"


def _context(request: ParseRequest) -> dict[str, object]:
    return {
        "today": request.today.isoformat(),
        "timezone": request.timezone,
        "user_language": request.language.value,
        "default_currency": request.default_currency,
        "spaces": [
            {
                "id": s.id,
                "name": s.name,
                "type": s.type.value,
                "base_currency": s.base_currency,
                **({"description": s.description} if s.description else {}),
            }
            for s in request.spaces
        ],
        "categories": [
            {"id": c.id, "space_id": c.space_id, "name": c.name, "kind": c.kind.value}
            for c in request.categories
        ],
    }


def _render(prompt: str, request: ParseRequest) -> str:
    return load_prompt(prompt).substitute(
        default_currency=request.default_currency,
        allowed_currencies=", ".join(request.allowed_currencies),
        today=request.today.isoformat(),
        timezone=request.timezone,
        context=json.dumps(_context(request), ensure_ascii=False, indent=1),
    )


def render_parse_text_prompt(request: ParseRequest) -> str:
    return _render(PARSE_TEXT_PROMPT, request)


def render_parse_image_prompt(request: ParseRequest) -> str:
    return _render(PARSE_IMAGE_PROMPT, request)


def render_parse_bank_prompt(request: ParseRequest) -> str:
    return _render(PARSE_BANK_PROMPT, request)
