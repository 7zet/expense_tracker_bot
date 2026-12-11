"""Space suggestion rules (CLAUDE.md §2.4).

Order: 1. explicit mention ("taksi 25k uy uchun" / "dinner 40$ for the trip") → 2. learned
SpaceHint rule → 3. LLM suggestion → 4. active space. Steps 1 and 2 are pure and live here.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Final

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


class SuggestionSource(StrEnum):
    """Why a draft landed in its space (logged at debug level)."""

    EXPLICIT = "explicit"
    HINT = "hint"
    LLM = "llm"
    ACTIVE = "active"
    FALLBACK = "fallback"  # the active space is not writable: first writable space


HINT_MIN_HITS: Final = 3
HINT_MIN_SHARE: Final = Decimal("0.8")


@dataclass(frozen=True, slots=True)
class HintCount:
    space_id: int
    hits: int
    category_id: int | None = None


def hint_rule(hints: Iterable[HintCount], candidate_space_ids: Iterable[int]) -> HintCount | None:
    """The learned space for a merchant: ≥ 3 hits there AND ≥ 80 % of the merchant's hits.

    Only candidate spaces (writable, not archived) count — in the numerator *and* the
    denominator: a finished trip or a space the user left is no longer a choice, so its old
    hits must neither be suggested nor block the rule for the remaining spaces.
    """
    candidates = set(candidate_space_ids)
    usable = [h for h in hints if h.space_id in candidates and h.hits > 0]
    total = sum(h.hits for h in usable)
    if total == 0:
        return None
    best = max(usable, key=lambda h: h.hits)
    if best.hits >= HINT_MIN_HITS and Decimal(best.hits) >= HINT_MIN_SHARE * total:
        return best
    return None
