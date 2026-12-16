"""Default category set seeded into every new space.

Category names are data (stored per space in `name_uz` / `name_en`, user-editable later),
so they live here rather than in the gettext catalogs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from app.domain.enums import TransactionKind


@dataclass(frozen=True, slots=True)
class DefaultCategory:
    emoji: str
    name_uz: str
    name_en: str
    kind: TransactionKind


_E = TransactionKind.EXPENSE
_I = TransactionKind.INCOME

DEFAULT_CATEGORIES: Final[tuple[DefaultCategory, ...]] = (
    # --- expenses
    DefaultCategory("🛒", "Oziq-ovqat", "Groceries", _E),
    DefaultCategory("🍔", "Kafe va restoran", "Cafes & restaurants", _E),
    DefaultCategory("🚕", "Transport", "Transport", _E),
    DefaultCategory("🏠", "Uy-joy", "Housing", _E),
    DefaultCategory("💡", "Kommunal to'lovlar", "Utilities", _E),
    DefaultCategory("📱", "Aloqa va internet", "Phone & internet", _E),
    DefaultCategory("💊", "Sog'liq", "Health", _E),
    DefaultCategory("👕", "Kiyim-kechak", "Clothing", _E),
    DefaultCategory("🎉", "Ko'ngilochar", "Entertainment", _E),
    DefaultCategory("📚", "Ta'lim", "Education", _E),
    DefaultCategory("🎁", "Sovg'alar", "Gifts", _E),
    DefaultCategory("💅", "Go'zallik va parvarish", "Beauty & care", _E),
    DefaultCategory("📦", "Boshqa xarajatlar", "Other expenses", _E),
    # --- income
    DefaultCategory("💼", "Oylik maosh", "Salary", _I),
    DefaultCategory("💻", "Frilans", "Freelance", _I),
    DefaultCategory("🎀", "Sovg'a va yordam", "Gifts received", _I),
    DefaultCategory("💰", "Boshqa daromad", "Other income", _I),
)


# Keywords -> `name_en` of a default category. Used only for fast-path messages, which no LLM
# sees. Short and unambiguous on purpose: no guess is better than a wrong one.
_KEYWORDS: Final[dict[TransactionKind, dict[str, str]]] = {
    _E: {
        "Groceries": "bozor bozorlik non go'sht sut meva sabzavot korzinka makro havas groceries",
        "Cafes & restaurants": """
            obed tushlik nonushta kofe choy osh somsa lavash kafe restoran evos maxway
            lunch breakfast dinner coffee cafe restaurant
        """,
        "Transport": "taksi avtobus metro benzin poyezd taxi bus fuel petrol parking",
        "Housing": "ijara kvartira rent",
        "Utilities": "svet gaz kommunal elektr utilities electricity",
        "Phone & internet": "internet telefon uzmobile beeline ucell mobiuz phone",
        "Health": "dori dorixona apteka shifokor pharmacy medicine doctor",
        "Clothing": "kiyim poyabzal ko'ylak clothes shoes",
        "Entertainment": "kino konsert netflix spotify cinema movie",
        "Education": "kitob kurs repetitor book books course",
        "Gifts": "sovg'a gift",
        "Beauty & care": "sartarosh salon haircut barber",
    },
    _I: {
        "Salary": "oylik maosh avans salary wage wages paycheck",
        "Freelance": "frilans freelance",
    },
}
_KEYWORD_INDEX: Final = {
    (kind, word): name_en
    for kind, names in _KEYWORDS.items()
    for name_en, words in names.items()
    for word in words.split()
}
_UZ_SUFFIXES: Final = ("ga", "ka", "qa", "da", "dan", "ni")


def guess_category(description: str | None, kind: TransactionKind) -> str | None:
    """`name_en` of the default category a short description clearly belongs to, else None.

    Uzbek case endings are ignored ("taksiga"). Words of two categories = no guess.
    """
    found = set()
    for word in (description or "").lower().split():
        stems = [word, *(word.removesuffix(s) for s in _UZ_SUFFIXES if word.endswith(s))]
        found |= {_KEYWORD_INDEX[kind, stem] for stem in stems if (kind, stem) in _KEYWORD_INDEX}
    return found.pop() if len(found) == 1 else None
