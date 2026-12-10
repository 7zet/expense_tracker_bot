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
