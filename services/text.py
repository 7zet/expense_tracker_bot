"""Matnni solishtirish va o'zbekcha formatlash."""

import re
from datetime import date

_CYRILLIC = {
    "а": "a", "б": "b", "в": "v", "г": "g", "ғ": "g", "д": "d", "е": "e", "ё": "yo", "ж": "j",
    "з": "z", "и": "i", "й": "y", "к": "k", "қ": "q", "л": "l", "м": "m", "н": "n", "о": "o",
    "ў": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "x", "ҳ": "h",
    "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "", "ы": "i", "ь": "", "э": "e", "ю": "yu",
    "я": "ya",
}
_TRANSLATE = str.maketrans({**_CYRILLIC, **dict.fromkeys("'`’‘ʻʼ´", "")})
_HONORIFICS = {"aka", "opa", "uka", "xola", "amaki", "toga"}

MONTHS = (
    "yanvar", "fevral", "mart", "aprel", "may", "iyun",
    "iyul", "avgust", "sentabr", "oktabr", "noyabr", "dekabr",
)
WEEKDAYS = ("dushanba", "seshanba", "chorshanba", "payshanba", "juma", "shanba", "yakshanba")


def normalize(text: str) -> str:
    """Registr, kirill/lotin va apostrof farqlarini yo'qotadi: "Тўй" -> "toy"."""
    return " ".join(re.findall(r"\w+", text.casefold().translate(_TRANSLATE)))


def name_key(name: str) -> str:
    """Ism kaliti: "Aziz aka" va "Aziz" bitta odam deb olinadi."""
    words = normalize(name).split()
    return " ".join([w for w in words if w not in _HONORIFICS] or words)


def matches(query: str, *fields: str | None) -> bool:
    """So'rovdagi har bir so'z maydonlardagi biror so'zga boshidan mos kelsa True.
    Ikki tomonlama: "azizning" so'rovi "aziz"ni topadi, "azi" ham topadi."""
    words = normalize(" ".join(f for f in fields if f)).split()
    return all(
        any(w.startswith(q) or (len(w) >= 3 and q.startswith(w)) for w in words)
        for q in name_key(query).split()
    )


def money(amount: int) -> str:
    return f"{amount:,}".replace(",", " ") + " so'm"


def compact_money(amount: int) -> str:
    """Grafik uchun qisqa: 4,5 mln, 180 ming."""
    for size, name in ((1_000_000_000, "mlrd"), (1_000_000, "mln"), (1_000, "ming")):
        # 999 950 "1000 ming" emas, "1 mln" bo'lishi uchun yaxlitlangan qiymat solishtiriladi
        if abs(amount) >= size - size / 2000:
            return f"{amount / size:.1f}".removesuffix(".0").replace(".", ",") + f" {name}"
    return str(amount)


def human_date(value: str | date, *, year: bool = False) -> str:
    d = date.fromisoformat(value) if isinstance(value, str) else value
    return f"{d.day}-{MONTHS[d.month - 1]}" + (f" {d.year}" if year else "")
