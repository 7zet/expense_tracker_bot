"""Versioned prompt files. Prompts are text files, never inline strings (CLAUDE.md §5)."""

from __future__ import annotations

from functools import cache
from pathlib import Path
from string import Template
from typing import Final

PROMPTS_DIR: Final = Path(__file__).resolve().parent


@cache
def load_prompt(name: str) -> Template:
    """`load_prompt("parse_text.v1")` → a `string.Template` (``$placeholders``)."""
    path = PROMPTS_DIR / f"{name}.txt"
    if not path.is_file() or path.parent != PROMPTS_DIR:
        raise FileNotFoundError(f"prompt {name!r} not found in {PROMPTS_DIR}")
    return Template(path.read_text(encoding="utf-8"))
