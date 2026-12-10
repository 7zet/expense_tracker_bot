"""Merchant name normalization — the key of the per-user learning table (`SpaceHint`)."""

from __future__ import annotations

import re
import unicodedata
from typing import Final

from app.domain.amount_parser import APOSTROPHES

MERCHANT_MAX_LENGTH: Final = 64

# Legal-form noise that does not identify a merchant ("OOO Korzinka", "Evos LLC", "Uzum MChJ").
LEGAL_FORMS: Final = frozenset(
    {"ooo", "mchj", "xk", "xususiy", "korxona", "llc", "ltd", "inc", "co", "ao", "aj", "qk", "ip"}
)

_NON_WORD: Final = re.compile(r"[^\w' ]+")
_SPACES: Final = re.compile(r"\s+")


def merchant_normalize(name: str | None) -> str | None:
    """'  "EVOS" LLC ' → 'evos'; "Oqtepa Lavash's" → "oqtepa lavash's"; '' → None.

    Lower-cased, accents stripped, apostrophe variants unified, punctuation and legal forms
    removed, whitespace collapsed, truncated to 64 characters.
    """
    if not name:
        return None
    text = unicodedata.normalize("NFKD", name.translate(APOSTROPHES))
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    text = _NON_WORD.sub(" ", text).replace("_", " ")
    words = [w.strip("'") for w in _SPACES.split(text)]
    words = [w for w in words if w and w not in LEGAL_FORMS]
    normalized = " ".join(words)[:MERCHANT_MAX_LENGTH].strip()
    return normalized or None
