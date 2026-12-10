"""Translation catalogs must be complete and in sync with the code.

Fails when:
- a string marked for translation in app/ is missing from the uz or en catalog,
- an entry is untranslated or fuzzy,
- a catalog keeps entries the code no longer uses,
- `{placeholders}` differ between msgid and translation,
- the committed .pot template is stale (run `make i18n`).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from aiogram.utils.i18n import I18n
from babel.messages.catalog import Catalog
from babel.messages.extract import extract_from_dir
from babel.messages.pofile import read_po

from app.bot.i18n import DOMAIN, LOCALES_DIR, compile_po
from app.domain.enums import Language

ROOT = Path(__file__).resolve().parents[2]
KEYWORDS = {"_": None, "gettext": None, "__": None, "lazy_gettext": None, "N_": None}
LOCALES = [lang.value for lang in Language]
PLACEHOLDER = re.compile(r"(?<!\{)\{([a-zA-Z_][a-zA-Z0-9_]*)(?:[!:][^}]*)?\}")


def _extracted_msgids() -> set[str]:
    msgids: set[str] = set()
    for _filename, _lineno, message, _comments, _context in extract_from_dir(
        ROOT / "app", method_map=[("**.py", "python")], keywords=KEYWORDS
    ):
        msgid = message[0] if isinstance(message, tuple) else message
        if msgid:
            msgids.add(msgid)
    return msgids


def _read(path: Path, locale: str | None = None) -> Catalog:
    with path.open("rb") as fp:
        return read_po(fp, locale=locale)


def _po_path(locale: str) -> Path:
    return LOCALES_DIR / locale / "LC_MESSAGES" / f"{DOMAIN}.po"


@pytest.fixture(scope="module")
def code_msgids() -> set[str]:
    msgids = _extracted_msgids()
    assert msgids, "no translatable strings found — is extraction broken?"
    return msgids


def test_template_is_up_to_date(code_msgids: set[str]) -> None:
    pot = _read(LOCALES_DIR / f"{DOMAIN}.pot")
    assert {m.id for m in pot if m.id} == code_msgids, "stale messages.pot — run `make i18n`"


@pytest.mark.parametrize("locale", LOCALES)
def test_catalog_is_complete(locale: str, code_msgids: set[str]) -> None:
    catalog = _read(_po_path(locale), locale)
    entries = {m.id: m for m in catalog if m.id}

    missing = code_msgids - set(entries)
    obsolete = set(entries) - code_msgids
    untranslated = sorted(str(k) for k, m in entries.items() if not m.string)
    fuzzy = sorted(str(k) for k, m in entries.items() if m.fuzzy)

    assert not missing, f"[{locale}] missing msgids (run `make i18n`): {sorted(missing)}"
    assert not obsolete, f"[{locale}] obsolete msgids (run `make i18n`): {sorted(obsolete)}"
    assert not untranslated, f"[{locale}] untranslated: {untranslated}"
    assert not fuzzy, f"[{locale}] fuzzy (review and clear the flag): {fuzzy}"


@pytest.mark.parametrize("locale", LOCALES)
def test_placeholders_match(locale: str) -> None:
    for message in _read(_po_path(locale), locale):
        if not message.id:
            continue
        expected = set(PLACEHOLDER.findall(str(message.id)))
        actual = set(PLACEHOLDER.findall(str(message.string)))
        assert expected == actual, f"[{locale}] placeholders differ in {message.id!r}"


@pytest.mark.parametrize("locale", LOCALES)
def test_html_tags_match(locale: str) -> None:
    tag = re.compile(r"</?[a-z]+>")
    for message in _read(_po_path(locale), locale):
        if message.id:
            assert sorted(tag.findall(str(message.id))) == sorted(
                tag.findall(str(message.string))
            ), f"[{locale}] HTML tags differ in {message.id!r}"


def test_loader_compiles_every_locale(i18n: I18n) -> None:
    assert set(i18n.available_locales) == set(LOCALES)
    assert i18n.default_locale == "uz"
    assert i18n.gettext("⚙️ Settings", locale="uz") == "⚙️ Sozlamalar"
    assert i18n.gettext("⚙️ Settings", locale="en") == "⚙️ Settings"


def test_compile_po_ignores_fuzzy(tmp_path: Path) -> None:
    po = tmp_path / "messages.po"
    po.write_text(
        'msgid ""\nmsgstr "Content-Type: text/plain; charset=utf-8\\n"\n\n'
        '#, fuzzy\nmsgid "Hello"\nmsgstr "Salom"\n\nmsgid "Bye"\nmsgstr "Xayr"\n',
        encoding="utf-8",
    )
    translations = compile_po(po, "uz")
    assert translations.gettext("Hello") == "Hello"
    assert translations.gettext("Bye") == "Xayr"


def test_missing_default_locale_is_an_error(tmp_path: Path) -> None:
    from app.bot.i18n import PoI18n

    with pytest.raises(RuntimeError, match="default locale"):
        PoI18n(path=tmp_path, default_locale="uz")
