import pytest

from services import fields
from services.errors import InvalidInput
from services.text import human_date, matches, money, name_key, normalize


def test_normalize_unifies_script_case_and_apostrophes():
    assert normalize("Тўй") == normalize("to‘y") == normalize("TO'Y") == normalize("toʻy") == "toy"


def test_name_key_drops_honorific_but_not_whole_name():
    assert name_key("Азиз ака") == name_key("aziz") == "aziz"
    assert name_key("Opa") == "opa"


def test_matches():
    assert matches("Azizning to'yi", "Aziz", "to'y")
    assert matches("azi", "Aziz Karimov")
    assert not matches("Aziz Karimov", "Aziz")
    assert not matches("Sardor", "Aziz", None)


def test_formatting():
    assert money(1_500_000) == "1 500 000 so'm"
    assert human_date("2026-12-20") == "20-dekabr"
    assert human_date("2026-12-20", year=True) == "20-dekabr 2026"


@pytest.mark.parametrize("bad", [0, -5, 1.5, "45000", True, None, 10**13])
def test_bad_amounts(ctx, bad):
    with pytest.raises(InvalidInput):
        fields.clean(ctx, "expense", {"amount": bad, "category": "ovqat", "spent_on": "2026-12-01"})


@pytest.mark.parametrize("bad", ["20.12.2026", "2026-02-30", "20261220", 5])
def test_bad_dates(bad):
    with pytest.raises(InvalidInput):
        fields.day(bad)


def test_unknown_field_rejected(ctx):
    with pytest.raises(InvalidInput):
        fields.clean(ctx, "client", {"name": "A", "user_id": 2})


def test_enum_accepts_spelling_variants(ctx):
    assert fields.one_of(fields.PROJECT_STATUSES)("S‘yomka kutilmoqda", ctx) == "s'yomka kutilmoqda"
