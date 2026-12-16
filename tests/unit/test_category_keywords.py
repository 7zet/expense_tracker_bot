from __future__ import annotations

import pytest

from app.domain.categories import _KEYWORDS, DEFAULT_CATEGORIES, guess_category
from app.domain.enums import TransactionKind

E, IN = TransactionKind.EXPENSE, TransactionKind.INCOME


@pytest.mark.parametrize(
    ("text", "kind", "expected"),
    [
        ("taksi", E, "Transport"),
        ("taksiga", E, "Transport"),
        ("korzinkadan bozorlik", E, "Groceries"),
        ("coffee", E, "Cafes & restaurants"),
        ("oylik tushdi", IN, "Salary"),
        ("oylik", E, None),  # income word, expense record
        ("taksi obed", E, None),  # two categories: no guess
        ("akamga", E, None),
        ("", E, None),
        (None, E, None),
    ],
)
def test_guess_category(text: str | None, kind: TransactionKind, expected: str | None) -> None:
    assert guess_category(text, kind) == expected


def test_keywords_point_at_default_categories() -> None:
    existing = {(c.kind, c.name_en) for c in DEFAULT_CATEGORIES}
    words = [(k, w) for k, names in _KEYWORDS.items() for v in names.values() for w in v.split()]
    assert {(k, name) for k, names in _KEYWORDS.items() for name in names} <= existing
    assert len(words) == len(set(words))  # a word belongs to one category
