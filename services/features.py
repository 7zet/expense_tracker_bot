"""Foydalanuvchi yoqib-o'chira oladigan modullar. Mijozlar, loyihalar va s'yomka kalendari asosiy qism:
ular har doim bor. Modul o'chirilsa, yozuvlari o'chmaydi, faqat ko'rinmaydi.

Har bir modulning tool, buyruq va avtomatik xabarlari modules/ ichida."""

from collections.abc import Iterable

from services.errors import InvalidInput

MODULES = {
    "finance": ("Pul va hisobotlar", "Harajat, to'lov, qarzlar, hisobot va Excel"),
    "tasks": ("Vazifa va eslatmalar", "Ishlar ro'yxati va vaqtli eslatmalar"),
    "equipment": ("Texnika", "Texnika ro'yxati, ijara va s'yomka oldi tayyorgarligi"),
    "files": ("Fayllar", "Loyiha fayllari qaysi diskda va zaxirasi bormi"),
    "templates": ("Shablonlar", "Tez-tez yuboriladigan tayyor matnlar"),
}

LANGUAGES = {
    "uz": "o'zbekcha, lotin alifbosida",
    "uz_cyrl": "o'zbekcha, kirill alifbosida",
    "ru": "ruscha",
    "en": "inglizcha",
}


def switch(off: Iterable[str], changes: dict[str, bool]) -> list[str]:
    """changes: {"finance": false}. O'chirilgan modullarning yangi ro'yxati."""
    if unknown := set(changes) - set(MODULES):
        raise InvalidInput(f"Noma'lum modul: {', '.join(sorted(unknown))}. Borlari: {', '.join(MODULES)}")
    if not all(isinstance(value, bool) for value in changes.values()):
        raise InvalidInput("Modul qiymati true yoki false bo'lishi kerak")
    state = {key: key not in set(off) for key in MODULES} | changes
    return [key for key, on in state.items() if not on]
