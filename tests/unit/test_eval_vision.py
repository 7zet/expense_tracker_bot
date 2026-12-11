"""scripts/eval_vision.py: sample loading, scoring and the friendly exits (no API calls)."""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from zoneinfo import ZoneInfo

import pytest

from app.ai.schemas import ParsedTransaction
from app.domain.enums import TransactionKind

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "eval_vision.py"
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 16
TZ = ZoneInfo("Asia/Tashkent")


@pytest.fixture(scope="module")
def ev() -> ModuleType:
    spec = importlib.util.spec_from_file_location("eval_vision", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["eval_vision"] = module  # dataclasses resolve annotations via sys.modules
    spec.loader.exec_module(module)
    return module


def write_sample(directory: Path, name: str, spec: dict[str, object] | None) -> None:
    (directory / f"{name}.jpg").write_bytes(JPEG)
    if spec is not None:
        (directory / f"{name}.json").write_text(json.dumps(spec), encoding="utf-8")


def parsed(**overrides: object) -> ParsedTransaction:
    data: dict[str, object] = {
        "kind": TransactionKind.EXPENSE,
        "amount": Decimal("45000.00"),
        "currency": "UZS",
        "merchant": "KORZINKA LLC",
        "occurred_at": datetime(2026, 12, 9, 14, 0, tzinfo=UTC),
    }
    data.update(overrides)
    return ParsedTransaction.model_validate(data)


def test_load_samples(ev: ModuleType, tmp_path: Path) -> None:
    write_sample(
        tmp_path,
        "click_1",
        {
            "caption": "uy uchun",
            "today": "2026-12-10",
            "transactions": [
                {
                    "kind": "expense",
                    "amount": "45000",
                    "currency": "uzs",
                    "merchant": "Korzinka",
                    "date": "2026-12-09",
                }
            ],
        },
    )
    write_sample(tmp_path, "cat", {"is_payment": False})
    write_sample(tmp_path, "orphan", None)
    samples = {s.name: s for s in ev.load_samples(tmp_path)}
    assert set(samples) == {"click_1", "cat"}
    click = samples["click_1"]
    assert click.is_payment
    assert click.caption == "uy uchun"
    assert click.today == date(2026, 12, 10)
    assert click.transactions[0].currency == "UZS"
    assert click.transactions[0].amount == Decimal(45000)
    assert not samples["cat"].is_payment


def test_score_sample(ev: ModuleType, tmp_path: Path) -> None:
    expected = ev.Expected("expense", Decimal(45000), "UZS", "Korzinka", date(2026, 12, 9))
    sample = ev.Sample("s", tmp_path / "s.jpg", True, (expected,))
    score = ev.Score()
    result = ev.score_sample(sample, [parsed()], score, TZ)
    assert all(result.values())
    wrong = ev.score_sample(sample, [parsed(amount=Decimal(4500), merchant=None)], score, TZ)
    assert wrong["amount"] is False
    assert wrong["merchant"] is False
    assert wrong["kind"] is True
    missing = ev.score_sample(sample, [], score, TZ)
    assert missing["is_payment"] is False
    assert score.fields["amount"] == [1, 3]

    not_payment = ev.Sample("n", tmp_path / "n.jpg", False, ())
    assert ev.score_sample(not_payment, [], score, TZ) == {"is_payment": True}
    table = "\n".join(ev.summary_table(score, 4))
    assert "| amount | 33% | 1 / 3 |" in table


def test_percentile_and_merchant(ev: ModuleType) -> None:
    assert ev.percentile([30.0, 10.0, 20.0], 50) == 20.0
    assert ev.percentile([1.0, 2.0, 3.0, 4.0], 95) == 4.0
    assert ev.merchant_matches(None, None)
    assert ev.merchant_matches("Yandex Go", "YANDEX GO taxi")
    assert not ev.merchant_matches("Evos", None)


def test_exits_without_key_or_samples(
    ev: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)  # no .env here
    monkeypatch.setenv("GEMINI_API_KEY", "")
    assert ev.main(["--dir", str(tmp_path)]) == 2
    assert "GEMINI_API_KEY is not set" in capsys.readouterr().out
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    assert ev.main(["--dir", str(tmp_path)]) == 2
    assert "No samples" in capsys.readouterr().out


async def test_run_with_mocked_provider(
    ev: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from app.ai.fake import FakeProvider
    from app.ai.schemas import LLMImageParseResult, LLMImageTransaction
    from app.config import Settings

    fake = FakeProvider(
        image_result=LLMImageParseResult(
            is_payment=True,
            transactions=[
                LLMImageTransaction(
                    kind="expense",
                    amount="45000",
                    currency="UZS",
                    merchant="Korzinka",
                    occurred_at="2026-12-09T19:00",
                )
            ],
        )
    )
    monkeypatch.setattr("app.ai.gemini.GeminiProvider", lambda **kwargs: fake)
    expected = ev.Expected("expense", Decimal(45000), "UZS", "Korzinka", date(2026, 12, 9))
    sample = ev.Sample("s", tmp_path / "s.jpg", True, (expected,), today=date(2026, 12, 10))
    bad = ev.Sample("bad", tmp_path / "bad.jpg", True, (expected,))
    settings = Settings(_env_file=None, gemini_api_key="k")
    assert await ev.run([(sample, JPEG), (bad, b"nope")], settings, "m", 0) == 0
    text = capsys.readouterr().out
    assert "skip bad.jpg" in text
    assert "| amount | 100% | 1 / 1 |" in text
    assert "model `m`" in text
