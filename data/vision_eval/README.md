# Vision eval samples

Real, **anonymized** images used by `scripts/eval_vision.py` to measure how well the photo
parser (Gemini vision + our post-validation) reads payments. The images and their expected
results are **git-ignored** — only this README is committed.

## What to add (5–10 samples is enough to start)

| # | Image | Why |
|---|---|---|
| 1–2 | Payment app screenshots (Click, Payme, Uzum, Paynet) — a shop / service payment | Most common input |
| 3 | A bank app payment screen (any bank) | Different layout, often Russian |
| 4 | A card-to-card transfer receipt (sent money) | Merchant = recipient, kind = expense |
| 5 | A received transfer / top-up | kind = income |
| 6–7 | Photos of paper receipts (Korzinka, Makro, a cafe) with several lines | Total vs. line items, blur, angle |
| 8 | A foreign-currency payment (USD card, online purchase) | Currency detection |
| 9 | A screenshot listing several payments (history) | Multiple transactions |
| 10 | Something that is **not** a payment (a chat, a photo, a balance screen) | Must be rejected |

Before adding: blur or crop card numbers, phone numbers, full names, account / transaction ids
and anything else personal. Keep the amount, currency, merchant and date readable.

## Format

For every image `<name>.jpg` (or `.jpeg`, `.png`, `.webp`) add `<name>.json` with the expected
result:

```json
{
  "caption": "uy uchun",
  "today": "2026-12-11",
  "is_payment": true,
  "transactions": [
    {
      "kind": "expense",
      "amount": "45000",
      "currency": "UZS",
      "merchant": "Korzinka",
      "date": "2026-12-09"
    }
  ]
}
```

- `caption` *(optional)* — sent with the image as if it were the Telegram caption.
- `today` *(optional)* — the date the image was "sent" (default: today); dates in the image are
  resolved relative to it and future dates are rejected, so set it for old screenshots.
- `is_payment` — `false` for negative samples (then `transactions` is `[]`). Defaults to
  `true` when `transactions` is not empty.
- `transactions` — in the order they appear in the image. `amount` is a decimal **string** in
  major units (`"45000"`, `"3.50"`); `merchant` and `date` (local `YYYY-MM-DD`) may be `null`
  when the image doesn't show them.

## Running

```bash
# needs GEMINI_API_KEY in .env (free tier: Google may use the images to improve its products)
uv run python scripts/eval_vision.py
uv run python scripts/eval_vision.py --model gemini-3.8-flash --delay 4   # compare models
```

The script prints Markdown tables: one row per sample (✅/❌ per field) and a summary with
per-field accuracy — `is_payment`, transaction `count`, `kind`, `amount` (exact), `currency`,
`merchant` (normalized, substring match) and `date` (local day) — plus latency p50 / p95.
It exits with code 2 and a clear message when the key or the samples are missing.
