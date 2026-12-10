import pytest

from app.domain.suggestion import find_space_mention

SPACES = [(1, "Shaxsiy"), (2, "Uy"), (3, "Trip"), (4, "Uy ta'miri")]


@pytest.mark.parametrize(
    ("text", "space_id", "remaining"),
    [
        ("taksi 25k uy uchun", 2, "taksi 25k"),
        ("uyga uchun non 8000", 2, "non 8000"),
        ("non 8000 uyga", 2, "non 8000"),
        ("dinner 40$ for the trip", 3, "dinner 40$"),
        ("taxi 10$ to trip", 3, "taxi 10$"),
        ("bo'yoq 300k uy ta‘miri uchun", 4, "bo'yoq 300k"),
    ],
)
def test_finds_explicit_mentions(text: str, space_id: int, remaining: str) -> None:
    mention = find_space_mention(text, SPACES)
    assert mention is not None
    assert mention.space_id == space_id
    assert mention.remaining_text == remaining


@pytest.mark.parametrize("text", ["taksi 25k", "uyda ovqat 50k", "trips are fun 5$", ""])
def test_no_mention(text: str) -> None:
    assert find_space_mention(text, SPACES) is None


def test_empty_names_are_ignored() -> None:
    assert find_space_mention("for the  trip", [(9, "  ")]) is None
