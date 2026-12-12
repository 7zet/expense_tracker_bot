"""Privacy filter for forwarded notifications.

Applied to the text **before** it is stored (`raw_inputs`), handed to a parser, sent to the
LLM or hashed for duplicate detection:

* card numbers — full (12–19 digits, contiguous or in groups of four) or already masked
  (``8600 12** **** 1234``, ``860012******1234``, ``*1234``, ``4169 58XX XXXX 1234``) — become
  ``****1234``: only the last four digits survive;
* balance fragments are removed: from a balance keyword (uz / ru / en: *balans*, *balance*,
  *qoldiq*, *остаток*, *баланс*, *доступно*, *available*…) to the end of its line or sentence.

The rules are generic on purpose — no bank-specific format is assumed. Masking errs on the
safe side: a 12+ digit reference number is masked as if it were a card.
"""

from __future__ import annotations

import hashlib
import re
from typing import Final

from app.domain.privacy import MASK, mask_full_cards, strip_controls

MASK_CHARS: Final = "*•xX"

# Groups of four (4-4-4[-4][-1..3]) or Amex-like 4-6-5, separated by one space or dash.
_GROUPED_PAN: Final = re.compile(
    r"(?<![\w*•])(?:\d{4}(?:[ -]\d{4}){2,3}(?:[ -]\d{1,3})?|\d{4}[ -]\d{6}[ -]\d{5})(?![\w*•])"
)
# Any run of 12+ digits, even glued to letters ("REF123456789012") — better masked than leaked.
_CONTIGUOUS_PAN: Final = re.compile(r"(?<!\d)\d{12,}(?!\d)")
# Masked PANs: up to four leading groups of digits / mask characters, then the last four
# digits (optionally glued to mask characters). Must contain at least one mask character.
_MASKED_PAN: Final = re.compile(
    r"(?<![\w*•])(?:[\d*•xX]{1,8}[ -]){0,4}(?:\d*[*•xX]+\d{4}|\d{4})(?![\w*•])"
)
_BALANCE: Final = re.compile(
    r"(?i)\b(?:balan[cs]|баланс|остат|ostat|qoldiq|қолдиқ|колдик|доступн|available)\w*"
    r"[^\n;]*?(?:[.;](?=[ \t]+[A-ZА-ЯЁЎҚҒҲ])|;|(?=\n|$))[ \t]*"
)
_BLANK_LINES: Final = re.compile(r"\n{3,}")
_TRAILING_SEP: Final = re.compile(r"[ \t]*[,:;|·•\-–—]+[ \t]*$")


def _last4(match: str) -> str:
    digits = re.sub(r"\D", "", match)
    return MASK + digits[-4:]


def _mask_masked(match: re.Match[str]) -> str:
    text = match.group(0)
    if not any(ch in MASK_CHARS for ch in text):
        return text  # a plain 4-digit number (year, amount, code) — not a card
    return _last4(text)


def mask_card_numbers(text: str) -> str:
    text = _GROUPED_PAN.sub(lambda m: _last4(m.group(0)), text)
    text = _CONTIGUOUS_PAN.sub(lambda m: _last4(m.group(0)), text)
    return _MASKED_PAN.sub(_mask_masked, text)


def strip_balances(text: str) -> str:
    lines = []
    for line in _BALANCE.sub("", text).split("\n"):
        stripped = _TRAILING_SEP.sub("", line.rstrip())
        if stripped.strip() or not line.strip():
            lines.append(stripped)
    return _BLANK_LINES.sub("\n\n", "\n".join(lines)).strip()


def sanitize_bank_text(text: str) -> str:
    """Mask card numbers to their last four digits and drop balance fragments."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace(" ", " ")
    return strip_balances(mask_card_numbers(text))


def sanitize_user_text(text: str) -> str:
    """Privacy filter for what people type, dictate or write under a photo.

    Only complete card numbers are masked, so ordinary messages ("2x5000", "taksi 25k") stay
    untouched. A text that mentions both a balance and a card is a pasted notification and
    gets the full treatment of forwarded ones.
    """
    text = strip_controls(text)
    if _BALANCE.search(text) and mask_card_numbers(text) != text:
        return sanitize_bank_text(text) or MASK
    return mask_full_cards(text)


def normalize_for_hash(sanitized: str) -> str:
    """Case- and whitespace-insensitive form of an already sanitized text."""
    return " ".join(sanitized.casefold().split())


def notification_hash(user_id: int, sanitized: str) -> str:
    """Duplicate key of a forwarded notification: sha256(user id + normalized text)."""
    payload = f"{user_id}\x00{normalize_for_hash(sanitized)}".encode()
    return hashlib.sha256(payload).hexdigest()
