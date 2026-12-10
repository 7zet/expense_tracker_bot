import pytest

from app.domain.merchant import MERCHANT_MAX_LENGTH, merchant_normalize


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Evos", "evos"),
        ('  "EVOS" LLC ', "evos"),
        ("OOO Korzinka", "korzinka"),
        ("Korzinka MChJ", "korzinka"),
        ("Oqtepa  Lavash", "oqtepa lavash"),
        ("O‘zbekiston Havo Yo'llari", "o'zbekiston havo yo'llari"),
        ("Yandex.Go", "yandex go"),
        ("Café Brasil", "cafe brasil"),
        ("Coca-Cola", "coca cola"),
        ("taksi", "taksi"),
        ("'quoted'", "quoted"),
        ("snake_case_name", "snake case name"),
        ("", None),
        (None, None),
        ("   ", None),
        ("!!!", None),
        ("LLC", None),
    ],
)
def test_merchant_normalize(raw: str | None, expected: str | None) -> None:
    assert merchant_normalize(raw) == expected


def test_same_merchant_written_differently_matches() -> None:
    variants = ["Evos", "EVOS", " evos ", "Evos LLC", '"Evos"', "evos."]
    assert {merchant_normalize(v) for v in variants} == {"evos"}


def test_truncated() -> None:
    result = merchant_normalize("x" * 200)
    assert result is not None
    assert len(result) == MERCHANT_MAX_LENGTH
