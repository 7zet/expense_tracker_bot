"""Renders a ParseRequest into the system prompt."""

from __future__ import annotations

import json
from typing import Final

from app.ai.prompts import load_prompt
from app.ai.schemas import ParseRequest

PARSE_TEXT_PROMPT: Final = "parse_text.v1"


def render_parse_text_prompt(request: ParseRequest) -> str:
    context = {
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
    return load_prompt(PARSE_TEXT_PROMPT).substitute(
        default_currency=request.default_currency,
        allowed_currencies=", ".join(request.allowed_currencies),
        today=request.today.isoformat(),
        timezone=request.timezone,
        context=json.dumps(context, ensure_ascii=False, indent=1),
    )
