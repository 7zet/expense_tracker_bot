"""Manual evaluation of the photo parser (Gemini vision) on real, anonymized samples.

    uv run python scripts/eval_vision.py                 # all samples in data/vision_eval/
    uv run python scripts/eval_vision.py --model gemini-3.8-flash --delay 4

Each sample is an image `<name>.jpg|.jpeg|.png|.webp` plus `<name>.json` with the expected
result (format: data/vision_eval/README.md). The script sends every image through the same
prompt, schema and post-validation as the bot (`GeminiProvider.parse_image` →
`validate_image_result`) and prints Markdown tables: per-sample results, per-field accuracy
(is_payment, kind, amount, currency, merchant, date) and latency p50/p95.

Needs GEMINI_API_KEY (env or .env). Makes real API calls — on the free tier Google may use the
images to improve its products, so only use anonymized samples.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Final
from zoneinfo import ZoneInfo

ROOT: Final = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:  # `python scripts/eval_vision.py` from the repo root
    sys.path.insert(0, str(ROOT))

from app.ai.parser import AIParser, ParseStatus  # noqa: E402
from app.ai.schemas import ImageInput, ParsedTransaction, ParseRequest  # noqa: E402
from app.config import Settings  # noqa: E402
from app.domain.enums import Language  # noqa: E402
from app.domain.images import sniff_image_type  # noqa: E402
from app.domain.merchant import merchant_normalize  # noqa: E402
from app.domain.money import SUPPORTED_CURRENCIES  # noqa: E402

DEFAULT_DIR: Final = ROOT / "data" / "vision_eval"
IMAGE_SUFFIXES: Final = (".jpg", ".jpeg", ".png", ".webp")
FIELDS: Final = ("kind", "amount", "currency", "merchant", "date")


def out(line: str = "") -> None:
    sys.stdout.write(line + "\n")


# --------------------------------------------------------------------------- samples
@dataclass(frozen=True, slots=True)
class Expected:
    kind: str
    amount: Decimal
    currency: str
    merchant: str | None = None
    date: date | None = None


@dataclass(frozen=True, slots=True)
class Sample:
    name: str
    image: Path
    is_payment: bool
    transactions: tuple[Expected, ...]
    caption: str = ""
    today: date | None = None


def _expected(raw: dict[str, Any]) -> Expected:
    try:
        amount = Decimal(str(raw["amount"]))
    except (KeyError, InvalidOperation) as exc:
        raise ValueError(f"bad amount in {raw!r}") from exc
    raw_date = raw.get("date")
    return Expected(
        kind=str(raw.get("kind", "expense")),
        amount=amount,
        currency=str(raw.get("currency", "UZS")).upper(),
        merchant=raw.get("merchant"),
        date=date.fromisoformat(raw_date) if raw_date else None,
    )


def load_samples(directory: Path) -> list[Sample]:
    """Every image with a sibling `.json`; images without one are reported and skipped."""
    samples = []
    for image in sorted(p for p in directory.iterdir() if p.suffix.lower() in IMAGE_SUFFIXES):
        spec_path = image.with_suffix(".json")
        if not spec_path.is_file():
            out(f"skip {image.name}: no {spec_path.name}")
            continue
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        transactions = tuple(_expected(t) for t in spec.get("transactions", []))
        samples.append(
            Sample(
                name=image.stem,
                image=image,
                is_payment=bool(spec.get("is_payment", bool(transactions))),
                transactions=transactions,
                caption=spec.get("caption") or "",
                today=date.fromisoformat(spec["today"]) if spec.get("today") else None,
            )
        )
    return samples


# --------------------------------------------------------------------------- scoring
@dataclass(slots=True)
class Score:
    """Per-field (correct, total) counters plus latencies."""

    fields: dict[str, list[int]] = field(
        default_factory=lambda: {f: [0, 0] for f in ("is_payment", "count", *FIELDS)}
    )
    latencies_ms: list[float] = field(default_factory=list)

    def add(self, name: str, ok: bool) -> None:
        self.fields[name][0] += int(ok)
        self.fields[name][1] += 1


def merchant_matches(expected: str | None, got: str | None) -> bool:
    want, have = merchant_normalize(expected), merchant_normalize(got)
    if want is None or have is None:
        return want == have
    return want == have or want in have or have in want


def compare(expected: Expected, got: ParsedTransaction | None, tz: ZoneInfo) -> dict[str, bool]:
    if got is None:
        return dict.fromkeys(FIELDS, False)
    got_date = got.occurred_at.astimezone(tz).date() if got.occurred_at else None
    return {
        "kind": got.kind.value == expected.kind,
        "amount": got.amount == expected.amount,
        "currency": got.currency == expected.currency,
        "merchant": merchant_matches(expected.merchant, got.merchant),
        "date": got_date == expected.date,
    }


def score_sample(
    sample: Sample, parsed: Sequence[ParsedTransaction], score: Score, tz: ZoneInfo
) -> dict[str, bool]:
    """Updates `score`; returns this sample's field results (transactions matched by order)."""
    found_payment = bool(parsed)
    score.add("is_payment", found_payment == sample.is_payment)
    result: dict[str, bool] = {"is_payment": found_payment == sample.is_payment}
    if not sample.is_payment:
        return result
    score.add("count", len(parsed) == len(sample.transactions))
    result["count"] = len(parsed) == len(sample.transactions)
    for index, expected in enumerate(sample.transactions):
        got = parsed[index] if index < len(parsed) else None
        for name, ok in compare(expected, got, tz).items():
            score.add(name, ok)
            result[name] = result.get(name, True) and ok
    return result


def percentile(values: Sequence[float], pct: float) -> float:
    if not values:
        return math.nan
    ordered = sorted(values)
    rank = max(0, math.ceil(pct / 100 * len(ordered)) - 1)
    return ordered[rank]


def summary_table(score: Score, samples: int) -> list[str]:
    lines = ["| field | accuracy | correct / total |", "|---|---|---|"]
    for name, (ok, total) in score.fields.items():
        if total:
            lines.append(f"| {name} | {ok / total:.0%} | {ok} / {total} |")
    lat = score.latencies_ms
    lines += [
        "",
        f"Samples: {samples} · latency p50 {percentile(lat, 50):.0f} ms · "
        f"p95 {percentile(lat, 95):.0f} ms",
    ]
    return lines


# --------------------------------------------------------------------------- run
def build_request(sample: Sample, settings: Settings) -> ParseRequest:
    tz = ZoneInfo(settings.default_timezone)
    return ParseRequest(
        text=sample.caption,
        today=sample.today or datetime.now(tz).date(),
        timezone=tz.key,
        language=Language.UZ,
        default_currency=settings.default_currency,
        allowed_currencies=tuple(sorted(SUPPORTED_CURRENCIES)),
    )


def _mark(ok: bool | None) -> str:
    return "–" if ok is None else ("✅" if ok else "❌")


def check_setup(directory: Path) -> tuple[Settings, list[Sample]] | None:
    """Settings + samples, or None after explaining what is missing."""
    settings = Settings()
    if not settings.gemini_api_key.get_secret_value().strip():
        out("GEMINI_API_KEY is not set (env or .env) — the vision eval needs a real Gemini key.")
        return None
    if not directory.is_dir() or not (samples := load_samples(directory)):
        out(
            f"No samples in {directory}. Add <name>.jpg + <name>.json pairs "
            "(see data/vision_eval/README.md)."
        )
        return None
    return settings, samples


async def run(
    samples: Sequence[tuple[Sample, bytes]], settings: Settings, model: str | None, delay: float
) -> int:
    from app.ai.gemini import GeminiProvider  # imported late: needs the SDK + key

    model = model or settings.gemini_model
    parser = AIParser(
        GeminiProvider(
            api_key=settings.gemini_api_key.get_secret_value().strip(),
            model=model,
            timeout_sec=settings.gemini_timeout_sec,
            max_attempts=settings.gemini_max_attempts,
        ),
        None,
    )
    tz = ZoneInfo(settings.default_timezone)
    score = Score()
    rows = [
        "| sample | status | ms | " + " | ".join(("is_payment", "count", *FIELDS)) + " |",
        "|---" * (3 + 2 + len(FIELDS)) + "|",
    ]
    for number, (sample, data) in enumerate(samples):
        if number and delay:
            await asyncio.sleep(delay)
        mime_type = sniff_image_type(data)
        if mime_type is None:
            out(f"skip {sample.image.name}: not a JPEG / PNG / WebP file")
            continue
        started = time.monotonic()
        outcome = await parser.parse_image(
            build_request(sample, settings), ImageInput(data, mime_type), user_id=0
        )
        elapsed = (time.monotonic() - started) * 1000
        if outcome.status in (ParseStatus.AI_ERROR, ParseStatus.RATE_LIMITED):
            rows.append(f"| {sample.name} | {outcome.status.value} | {elapsed:.0f} |")
            continue
        score.latencies_ms.append(elapsed)
        result = score_sample(sample, outcome.transactions, score, tz)
        cells = " | ".join(_mark(result.get(name)) for name in ("is_payment", "count", *FIELDS))
        rows.append(f"| {sample.name} | {outcome.status.value} | {elapsed:.0f} | {cells} |")

    out(f"## Vision eval · model `{model}`")
    out()
    for line in rows:
        out(line)
    out()
    for line in summary_table(score, len(samples)):
        out(line)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    args.add_argument("--dir", type=Path, default=DEFAULT_DIR, help="samples directory")
    args.add_argument("--model", default=None, help="Gemini model (default: GEMINI_MODEL)")
    args.add_argument(
        "--delay", type=float, default=0.0, help="seconds between calls (free-tier RPM limits)"
    )
    ns = args.parse_args(argv)
    setup = check_setup(ns.dir)
    if setup is None:
        return 2
    settings, samples = setup
    loaded = [(sample, sample.image.read_bytes()) for sample in samples]
    return asyncio.run(run(loaded, settings, ns.model, ns.delay))


if __name__ == "__main__":
    raise SystemExit(main())
