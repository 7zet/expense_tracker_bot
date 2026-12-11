# Bank / card notification samples

Real, **anonymized** notifications that users forward to the bot. Per-bank parsers in
`app/bank_parsers/` are written **only** from these samples — never from guessed formats.
`tests/unit/test_bank_fixtures.py` turns every sample into a test case automatically; with no
samples the test is skipped.

## Layout

```
tests/fixtures/bank_messages/
└── <source>/                 # one folder per notification source, e.g. the bank bot's name
    ├── <name>.txt            # the notification text exactly as forwarded (after anonymizing)
    └── <name>.json           # the expected result
```

`<source>` and `<name>`: lower-case `a-z0-9_`, e.g. `examplebank_bot/purchase_uzs.txt`.
Add several samples per source: purchase, transfer out, incoming transfer / salary, cash
withdrawal, foreign currency, and the "no transaction" kinds (OTP code, declined payment,
promotion) — the latter are just as important.

## Expected result (`<name>.json`)

```json
{
  "parser": "examplebank",
  "origin": {"type": "user", "username": "examplebank_bot", "is_bot": true},
  "transactions": [
    {
      "kind": "expense",
      "amount": "45000.00",
      "currency": "UZS",
      "merchant": "SHOP NAME",
      "occurred_at": "2026-12-11T13:20:00+05:00",
      "card_last4": "1234"
    }
  ]
}
```

- `parser` — the `name` of the parser that must recognise the sample; `null` = no registered
  parser should match (the message goes to the LLM fallback).
- `origin` (optional) — what Telegram reports as the forward origin (`app.bank_parsers.ForwardOrigin`:
  `type` = `user` | `hidden_user` | `chat` | `channel`, plus `username`, `name`, `is_bot`).
  Copy it from the real forward; for a person (not a bot) leave the name out.
- `transactions` — `[]` (or omitted) for OTP / declined / promotional messages. Fields as in
  `app.bank_parsers.BankTransaction`: `kind` (`expense`|`income`), `amount` (decimal string,
  never a JSON number), `currency` (ISO 4217), `merchant`, `occurred_at` (ISO 8601 with offset),
  `card_last4`. Omit fields the notification does not contain.

The test sanitizes the text first (as the bot does), checks that no 12+ digit number or balance
survived, runs the registry and compares the result with `transactions`.

## Anonymization rules (before committing a sample)

Keep the format **byte for byte** — spacing, line breaks, punctuation, emoji, letter case and
the language. Only replace values:

| What | Rule |
|---|---|
| Card numbers | Keep only the last 4 digits; mask the rest exactly the way the bank masks it (`8600 **** **** 1234` → keep as is, a full number → replace the middle digits with `*`). |
| Names, phone numbers, account / IBAN / contract numbers, addresses | Replace with fake values of the **same shape** (`ALI VALIYEV` → `TEST USER`, `+998 90 123 45 67` → `+998 00 000 00 00`). |
| Balance / available funds | May stay (the sanitizer must remove it — that is tested), or replace the number with a fake one. |
| Amounts, currencies, dates, times, merchant names, operation types | **Keep** — that is what the parser reads. Change an amount only if it is private, keeping its format (`1 234 567,89`). |
| Transaction / reference ids, auth codes | Replace with fake digits of the same length. |

Never commit anything you would not post publicly. Samples are part of the open-source repo.
