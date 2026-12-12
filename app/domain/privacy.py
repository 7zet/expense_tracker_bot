"""Text hygiene shared by every input channel (pure)."""

from __future__ import annotations

import re
import unicodedata
from typing import Final

MASK: Final = "****"

# Complete card numbers only: 4-4-4-4[-1..3] / Amex 4-6-5 with one space or dash between the
# groups, or 13+ digits in a row. Deliberately narrower than the filter for forwarded bank
# messages (`app.bank_parsers.sanitize`): in typed text "2x5000" or "2000 3000" are prices.
_FULL_CARD: Final = re.compile(
    r"(?<![\w*•])(?:\d{4}(?:[ -]\d{4}){3}(?:[ -]\d{1,3})?|\d{4}[ -]\d{6}[ -]\d{5})(?![\w*•])"
    r"|(?<!\d)\d{13,}(?!\d)"
)
_KEPT_CONTROLS: Final = frozenset("\n\r\t")


def mask_full_cards(text: str) -> str:
    """Replace every complete card number by `****` + its last four digits."""
    return _FULL_CARD.sub(lambda m: MASK + re.sub(r"\D", "", m.group(0))[-4:], text)


def strip_controls(text: str) -> str:
    """Drop control characters (PostgreSQL rejects NUL, the rest only garble messages)."""
    return "".join(ch for ch in text if ch in _KEPT_CONTROLS or unicodedata.category(ch) != "Cc")


def clean_line(text: str) -> str:
    """One line of user- or model-supplied text: no controls, single spaces, cards masked."""
    return " ".join(mask_full_cards(strip_controls(text)).split())
