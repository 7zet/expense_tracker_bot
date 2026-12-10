"""gettext setup for the bot (aiogram.utils.i18n).

Catalogs live in `app/bot/locales/<locale>/LC_MESSAGES/messages.po`. They are compiled
**in memory at startup** (Babel `read_po` → `write_mo`), so no `.mo` build artefacts are needed:
the same code path works in Docker images, in the dev stack (source bind-mounted), in tests and
in CI. Fuzzy entries are ignored, like `pybabel compile` does.

Usage in handlers::

    from aiogram.utils.i18n import gettext as _
    _("Settings")

Strings that must be defined before a locale is active (button labels, command descriptions)
are marked with :func:`N_` and translated later with ``_(CONSTANT)``.
"""

from __future__ import annotations

import gettext
from io import BytesIO
from pathlib import Path
from typing import Final

from aiogram.utils.i18n import I18n
from babel.messages.mofile import write_mo
from babel.messages.pofile import read_po

from app.domain.enums import DEFAULT_LANGUAGE

LOCALES_DIR: Final = Path(__file__).resolve().parent / "locales"
DOMAIN: Final = "messages"


def N_(message: str) -> str:  # noqa: N802 - conventional gettext marker name
    """Mark a string for extraction without translating it (translate later with `_()`)."""
    return message


def compile_po(po_path: Path, locale: str) -> gettext.GNUTranslations:
    with po_path.open("rb") as fp:
        catalog = read_po(fp, locale=locale, domain=DOMAIN)
    buffer = BytesIO()
    write_mo(buffer, catalog, use_fuzzy=False)
    buffer.seek(0)
    return gettext.GNUTranslations(buffer)


class PoI18n(I18n):
    """`I18n` that loads `.po` catalogs directly instead of pre-compiled `.mo` files."""

    def find_locales(self) -> dict[str, gettext.GNUTranslations]:
        translations: dict[str, gettext.GNUTranslations] = {}
        for po_path in sorted(self.path.glob(f"*/LC_MESSAGES/{self.domain}.po")):
            locale = po_path.parent.parent.name
            translations[locale] = compile_po(po_path, locale)
        if self.default_locale not in translations:
            raise RuntimeError(f"default locale {self.default_locale!r} has no catalog")
        return translations


def create_i18n() -> I18n:
    return PoI18n(path=LOCALES_DIR, default_locale=DEFAULT_LANGUAGE.value, domain=DOMAIN)
