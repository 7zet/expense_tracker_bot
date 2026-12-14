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

_LATIN = {
    **_CYRILLIC, "ғ": "g'", "ў": "o'", "ъ": "'",
}
# Yozishmalarda ko'p uchraydigan qisqartmalar. Faqat butun so'z almashtiriladi
_SHORT = {
    "mn": "men", "sn": "sen", "bn": "bilan", "mnga": "menga", "krk": "kerak", "kere": "kerak",
    "qnch": "qancha", "qnaqa": "qanaqa", "nma": "nima", "nmaga": "nimaga", "hzr": "hozir", "xzr": "hozir",
    "bgn": "bugun", "rhmt": "rahmat", "rxmt": "rahmat", "rxm": "rahmat", "iltmos": "iltimos",
    "tlf": "telefon", "zkz": "zakaz", "mlyon": "million",
}
_VOWELS = "аеёиоуўэюяы"
# Faqat ruscha matnda uchraydigan harf va so'zlar
_RUSSIAN = re.compile(r"[ыщ]|\b(и|в|на|не|что|как|мне|я|сколько|за|с|по|это|для|нужно|когда|кто)\b")

MONTHS = (
    "yanvar", "fevral", "mart", "aprel", "may", "iyun",
    "iyul", "avgust", "sentabr", "oktabr", "noyabr", "dekabr",
)
WEEKDAYS = ("dushanba", "seshanba", "chorshanba", "payshanba", "juma", "shanba", "yakshanba")


def normalize(text: str) -> str:
    """Registr, kirill/lotin va apostrof farqlarini yo'qotadi: "Тўй" -> "toy"."""
    return " ".join(re.findall(r"\w+", text.casefold().translate(_TRANSLATE)))


def to_latin(text: str) -> str:
    """O'zbek kirilli -> lotin, o'qish uchun: "Тўй бўлди" -> "To'y bo'ldi"."""
    result = []
    for index, char in enumerate(text):
        low = char.lower()
        if low not in _LATIN:
            result.append(char)
            continue
        before = text[index - 1].lower() if index else ""
        latin = _LATIN[low]
        if low == "е" and (not before.isalpha() or before in _VOWELS + "ъь"):
            latin = "ye"
        if char != low:
            around = text[index - 1 : index] + text[index + 1 : index + 2]
            latin = latin.upper() if around.isupper() else latin.capitalize()
        result.append(latin)
    return "".join(result)


def reading(text: str) -> str | None:
    """Modelga yordam: kirillcha yoki qisqartirilgan o'zbekcha matnning to'liq lotincha o'qilishi.
    Ruscha matn o'girilmaydi. None: qo'shimcha kerak emas."""
    if _RUSSIAN.search(text.lower()):
        return None
    full = re.sub(r"[\w'`’‘ʻʼ]+", lambda m: _SHORT.get(m[0].lower(), m[0]), to_latin(text))
    return full if full != text else None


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
