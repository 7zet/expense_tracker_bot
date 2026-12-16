"""Deterministic fast-path parser for simple messages (no API call).

Handles messages of the shape ``<words> <amount>`` or ``<amount> <words>``::

    taksi 25k            obed 45 ming        kofe 3$          non 8000
    1.5 mln oylik        45 000              $12.50 lunch     benzin 200 ming so'm

Supported: multipliers ``k / ming / mln / million / milliard / mlrd``, decimals with ``.`` or
``,``, digit groups separated by spaces (``45 000``) or by ``.`` / ``,`` (``45.000``), and
currency markers before or after the number (``$ € ₽ so'm sum uzs usd eur rub`` …).

"kecha" / "yesterday" and "bugun" / "today" set ``days_ago`` and are dropped from the
description; any other time word ("dushanba", "last week") goes to the LLM.

The parser is deliberately conservative: anything it is not sure about (two numbers, digits
inside the words, long sentences, unknown suffixes) returns ``None`` and the message goes to
the LLM parser instead. Amounts are :class:`~decimal.Decimal` only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Final

from app.domain.enums import TransactionKind
from app.domain.money import MAX_AMOUNT

MAX_MESSAGE_LENGTH: Final = 80
MAX_DESCRIPTION_WORDS: Final = 5

APOSTROPHES: Final = str.maketrans(dict.fromkeys("ʻʼ‘’`´ʹ′", "'"))

MULTIPLIERS: Final = {
    "k": Decimal(1_000),
    "ming": Decimal(1_000),
    "thousand": Decimal(1_000),
    "mln": Decimal(1_000_000),
    "mil": Decimal(1_000_000),
    "million": Decimal(1_000_000),
    "millions": Decimal(1_000_000),
    "mlrd": Decimal(1_000_000_000),
    "milliard": Decimal(1_000_000_000),
    "billion": Decimal(1_000_000_000),
}

CURRENCY_MARKERS: Final = {
    "$": "USD",
    "usd": "USD",
    "dollar": "USD",
    "dollars": "USD",
    "dollor": "USD",
    "€": "EUR",
    "eur": "EUR",
    "euro": "EUR",
    "yevro": "EUR",
    "₽": "RUB",
    "rub": "RUB",
    "rubl": "RUB",
    "ruble": "RUB",
    "rubles": "RUB",
    "so'm": "UZS",
    "som": "UZS",
    "sum": "UZS",
    "uzs": "UZS",
}

# Words that turn a message into income ("1.5 mln oylik", "salary 2000$").
INCOME_WORDS: Final = frozenset(
    {
        "oylik",
        "maosh",
        "avans",
        "daromad",
        "tushdi",
        "tushum",
        "keldi",
        "bonus",
        "premiya",
        "salary",
        "income",
        "wage",
        "wages",
        "paycheck",
        "earned",
        "received",
    }
)

DAY_WORDS: Final = {"bugun": 0, "bugungi": 0, "today": 0, "kecha": 1, "kechagi": 1, "yesterday": 1}

# Dates the fast path can't resolve: saving the record as "now" would be silently wrong.
OTHER_TIME_WORDS: Final = frozenset(
    {
        "dushanba",
        "seshanba",
        "chorshanba",
        "payshanba",
        "juma",
        "shanba",
        "yakshanba",
        "o'tgan",
        "avvalgi",
        "oldin",
        "oldingi",
        "ertaga",
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
        "last",
        "ago",
        "tomorrow",
    }
)

# "spent 12 usd on netflix": not part of the merchant when they start the description.
_LEADING_FILLERS: Final = frozenset({"i", "spent", "paid", "on", "for"})

_SYMBOLS: Final = "$€₽"
_NUMBER_TOKEN: Final = re.compile(
    rf"^(?P<pre>[{_SYMBOLS}])?(?P<num>\d[\d.,]*)(?P<rest>[^\d]*)$", re.IGNORECASE
)
_DIGIT_GROUP: Final = re.compile(r"^\d{3}([.,]\d+)?$")
_LEADING_GROUP: Final = re.compile(r"^\d{1,3}$")
_WORD: Final = re.compile(r"^[^\W\d_]+(?:['-][^\W\d_]+)*'?$")
_TRAILING_PUNCT: Final = ".,;:!?"


@dataclass(frozen=True, slots=True)
class ParsedAmount:
    amount: Decimal
    currency: str | None  # None = "use the space's default currency"


@dataclass(frozen=True, slots=True)
class FastParse:
    amount: Decimal
    currency: str | None
    description: str  # may be empty ("45 000")
    kind: TransactionKind
    days_ago: int | None = None  # 0 = "bugun", 1 = "kecha", None = no day in the message


def normalize_text(text: str) -> str:
    return " ".join(text.translate(APOSTROPHES).split())


def _parse_number(raw: str, *, has_multiplier: bool) -> Decimal | None:
    """Turn '45.000', '1,5', '1,234.56', '12' into a Decimal; None if ambiguous/invalid."""
    seps = [c for c in raw if c in ".,"]
    if raw[-1] in ".,":
        return None
    if not seps:
        digits = raw
    elif len(set(seps)) == 2:
        # '1,234.56' / '1.234,56': the last separator is the decimal point.
        decimal_sep = raw[-1 - raw[::-1].index(seps[-1])]
        thousands_sep = "," if decimal_sep == "." else "."
        integer, _, fraction = raw.rpartition(decimal_sep)
        groups = integer.split(thousands_sep)
        if not _is_grouped(groups):
            return None
        digits = "".join(groups) + "." + fraction
    else:
        sep = seps[0]
        parts = raw.split(sep)
        if len(parts) > 2:
            # '1.234.567' — only valid as thousands groups.
            if not _is_grouped(parts):
                return None
            digits = "".join(parts)
        else:
            integer, fraction = parts
            # '45.000' / '1,500' without a multiplier read as thousands; '1.5' / '3,50' as decimals.
            if len(fraction) == 3 and len(integer) <= 3 and not has_multiplier:
                digits = integer + fraction
            else:
                digits = f"{integer}.{fraction}"
    try:
        value = Decimal(digits)
    except InvalidOperation:  # pragma: no cover - regex guarantees digits
        return None
    return value


def _is_grouped(groups: list[str]) -> bool:
    return (
        bool(groups)
        and 1 <= len(groups[0]) <= 3
        and groups[0].isdigit()
        and all(len(g) == 3 and g.isdigit() for g in groups[1:])
    )


def _merge_digit_groups(tokens: list[str]) -> list[str]:
    """['45', '000', 'so'm'] → ['45000', "so'm"] (thousands written with spaces)."""
    merged: list[str] = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if _LEADING_GROUP.match(token):
            j = i + 1
            while j < len(tokens) and _DIGIT_GROUP.match(tokens[j]):
                # Allow a decimal tail only on the last group: '1 500,50'.
                token += tokens[j]
                j += 1
                if not tokens[j - 1].isdigit():
                    break
            merged.append(token)
            i = j
        else:
            merged.append(token)
            i += 1
    return merged


def _split_suffix(rest: str) -> tuple[str | None, str | None] | None:
    """Split an attached suffix such as 'k', 'mln$', "ming so'm", '$' into (multiplier, currency).

    Returns None for an unknown suffix (e.g. '25ta').
    """
    rest = rest.strip()
    if not rest:
        return None, None
    for mult in sorted(MULTIPLIERS, key=len, reverse=True):
        if rest.startswith(mult):
            tail = rest[len(mult) :].strip()
            if not tail:
                return mult, None
            if tail in CURRENCY_MARKERS:
                return mult, CURRENCY_MARKERS[tail]
    if rest in CURRENCY_MARKERS:
        return None, CURRENCY_MARKERS[rest]
    return None


def _strip_punct(token: str) -> str:
    return token.strip(_TRAILING_PUNCT) if token not in _SYMBOLS else token


def parse_simple_message(text: str) -> FastParse | None:
    """Parse a simple '<what> <amount>' message, or return None when not confident."""
    normalized = normalize_text(text).lower()
    if not normalized or len(normalized) > MAX_MESSAGE_LENGTH or "\n" in text.strip():
        return None
    tokens = [t for t in (_strip_punct(t) for t in normalized.split(" ")) if t]
    tokens = _merge_digit_groups(tokens)

    number_positions = [i for i, t in enumerate(tokens) if any(c.isdigit() for c in t)]
    if len(number_positions) != 1:
        return None
    pos = number_positions[0]
    match = _NUMBER_TOKEN.match(tokens[pos])
    if match is None:
        return None

    consumed = {pos}
    currency: str | None = None
    if match["pre"]:
        currency = CURRENCY_MARKERS[match["pre"]]
    suffix = _split_suffix(match["rest"])
    if suffix is None:
        return None
    multiplier, suffix_currency = suffix

    # Detached multiplier / currency after the number: "45 ming", "3 $", "1.5 mln so'm".
    nxt = pos + 1
    if (
        multiplier is None
        and suffix_currency is None
        and nxt < len(tokens)
        and tokens[nxt] in MULTIPLIERS
    ):
        multiplier = tokens[nxt]
        consumed.add(nxt)
        nxt += 1
    if suffix_currency is None and nxt < len(tokens) and tokens[nxt] in CURRENCY_MARKERS:
        suffix_currency = CURRENCY_MARKERS[tokens[nxt]]
        consumed.add(nxt)
    # Detached currency before the number: "$ 3", "usd 100".
    if currency is None and pos > 0 and tokens[pos - 1] in CURRENCY_MARKERS:
        currency = CURRENCY_MARKERS[tokens[pos - 1]]
        consumed.add(pos - 1)

    if currency and suffix_currency and currency != suffix_currency:
        return None
    currency = currency or suffix_currency

    value = _parse_number(match["num"], has_multiplier=multiplier is not None)
    if value is None:
        return None
    if multiplier is not None:
        value *= MULTIPLIERS[multiplier]
    if value <= 0 or value > MAX_AMOUNT:
        return None

    words = [t for i, t in enumerate(tokens) if i not in consumed]
    if len(words) > MAX_DESCRIPTION_WORDS or not all(_WORD.match(w) for w in words):
        return None
    if any(w in MULTIPLIERS or w in CURRENCY_MARKERS for w in words):
        return None  # e.g. "k 25" or a second currency marker — ambiguous
    days = {DAY_WORDS[w] for w in words if w in DAY_WORDS}
    if len(days) > 1 or any(w in OTHER_TIME_WORDS for w in words):
        return None
    words = [w for w in words if w not in DAY_WORDS]
    kind = (
        TransactionKind.INCOME if any(w in INCOME_WORDS for w in words) else TransactionKind.EXPENSE
    )
    while words and words[0] in _LEADING_FILLERS:
        words.pop(0)
    if value == value.to_integral_value():
        value = value.quantize(Decimal(1))
    return FastParse(
        amount=value,
        currency=currency,
        description=" ".join(words),
        kind=kind,
        days_ago=days.pop() if days else None,
    )


def parse_amount(text: str) -> ParsedAmount | None:
    """Parse a bare amount ('25k', '45 000', '3.5$', '1,5 mln so'm') — used when editing."""
    result = parse_simple_message(text)
    if result is None or result.description or result.days_ago is not None:
        return None
    return ParsedAmount(amount=result.amount, currency=result.currency)
