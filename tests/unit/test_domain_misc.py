import pytest

from app.domain.categories import DEFAULT_CATEGORIES
from app.domain.enums import Language, Role, Source, SpaceType, TransactionKind
from app.domain.spaces import SPACE_NAME_MAX_LENGTH, InvalidSpaceNameError, normalize_space_name
from app.services.users import guess_language


def test_enum_values_are_stable() -> None:
    # Stored in the DB: renaming a value needs a migration.
    assert [e.value for e in SpaceType] == ["personal", "team", "trip", "project"]
    assert [e.value for e in Role] == ["owner", "admin", "member", "viewer"]
    assert [e.value for e in TransactionKind] == ["expense", "income"]
    assert [e.value for e in Source] == [
        "text",
        "voice",
        "photo",
        "bank_forward",
        "manual",
        "recurring",
    ]
    assert [e.value for e in Language] == ["uz", "en"]


def test_default_categories() -> None:
    expenses = [c for c in DEFAULT_CATEGORIES if c.kind is TransactionKind.EXPENSE]
    incomes = [c for c in DEFAULT_CATEGORIES if c.kind is TransactionKind.INCOME]
    assert 10 <= len(expenses) <= 14
    assert 3 <= len(incomes) <= 5
    for kind_items in (expenses, incomes):
        assert len({c.name_uz for c in kind_items}) == len(kind_items)
        assert len({c.name_en for c in kind_items}) == len(kind_items)
    for c in DEFAULT_CATEGORIES:
        assert c.emoji
        assert 0 < len(c.name_uz) <= 64
        assert 0 < len(c.name_en) <= 64


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("Uy", "Uy"), ("  Trip   to  Samarkand ", "Trip to Samarkand"), ("x" * 64, "x" * 64)],
)
def test_normalize_space_name(raw: str, expected: str) -> None:
    assert normalize_space_name(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "x" * (SPACE_NAME_MAX_LENGTH + 1)])
def test_normalize_space_name_rejects(raw: str) -> None:
    with pytest.raises(InvalidSpaceNameError):
        normalize_space_name(raw)


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("en", Language.EN),
        ("en-US", Language.EN),
        ("EN_gb", Language.EN),
        ("uz", Language.UZ),
        ("ru", Language.UZ),
        ("", Language.UZ),
        (None, Language.UZ),
    ],
)
def test_guess_language(code: str | None, expected: Language) -> None:
    assert guess_language(code) is expected
