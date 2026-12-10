"""Explicit space mentions in user input (CLAUDE.md §2.4, step 1).

"taksi 25k uy uchun" / "dinner 40$ for the trip" → the space named "Uy" / "Trip".
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from app.domain.amount_parser import normalize_text


@dataclass(frozen=True, slots=True)
class SpaceMention:
    space_id: int
    remaining_text: str  # the input with the mention cut out


def find_space_mention(text: str, spaces: Iterable[tuple[int, str]]) -> SpaceMention | None:
    """Find "<name> uchun" / "<name>ga" / "for (the) <name>" / "to (the) <name>".

    Longer names win ("Uy ta'miri" before "Uy"). Matching ignores case and apostrophe variants.
    Returns None when no space is mentioned explicitly.
    """
    normalized = normalize_text(text)
    for space_id, name in sorted(spaces, key=lambda s: len(s[1]), reverse=True):
        clean_name = normalize_text(name)
        if not clean_name:
            continue
        escaped = re.escape(clean_name)
        patterns = (
            rf"(?<!\w){escaped}(?:ga|ning)?\s+uchun(?!\w)",
            rf"(?<!\w)(?:for|to|in)\s+(?:the\s+|my\s+|our\s+)?{escaped}(?!\w)",
            rf"(?<!\w){escaped}(?:ga|dan)(?!\w)",
        )
        for pattern in patterns:
            match = re.search(pattern, normalized, flags=re.IGNORECASE)
            if match:
                remaining = (normalized[: match.start()] + normalized[match.end() :]).strip()
                return SpaceMention(space_id=space_id, remaining_text=" ".join(remaining.split()))
    return None
