# STT eval samples

Real voice recordings used by `scripts/benchmark_stt.py` to measure word / character error rate
(WER / CER) and latency of the speech-to-text configurations (rubaistt alone, BuzzASR alone, the
cascade, Groq) and to tune `STT_CASCADE_THRESHOLD`. The recordings and the manifest are
**git-ignored** — only this README is committed. Record only yourself or people who agreed.

## What to record (20–50 clips is a good start)

Short messages, exactly like a user would send to the bot (2–15 s each):

| Share | What | Examples |
|---|---|---|
| ~40 % | Simple expense, number words | "taksi yigirma besh ming", "obed qirq besh ming so'm" |
| ~15 % | Shorthand / mixed numbers | "kofe o'n ikki ming", "benzin ikki yuz ming", "bir yarim million oylik tushdi" |
| ~15 % | Merchant + place + time | "kecha Korzinkadan oziq-ovqat oldim uch yuz ming" |
| ~10 % | Two records in one message | "taksi yigirma ming, obed ellik ming" |
| ~10 % | Foreign currency | "kofe uch dollar", "ijara besh yuz dollar" |
| ~10 % | English (`"lang": "en"`) | "coffee three dollars", "lunch forty five thousand sum" |

Vary the conditions: phone mic in a quiet room, street / car noise, fast and slow speech,
Tashkent dialect and other regions, different speakers. Telegram voice messages are fine as
they are: save them from Telegram Desktop (*Save as…* → `.ogg`), or record with any app
(`.ogg`, `.oga`, `.mp3`, `.m4a`, `.wav` — ffmpeg converts everything to 16 kHz mono).

## Layout

```
data/stt_eval/
├── README.md            (committed)
├── manifest.jsonl       (git-ignored)
└── audio/               (git-ignored)
    ├── taksi_01.ogg
    └── ...
```

`manifest.jsonl` — one JSON object per line, `audio` relative to this folder, `text` = what was
actually said (the reference), `lang` = `uz` (default) or `en`:

```json
{"audio": "audio/taksi_01.ogg", "text": "taksi yigirma besh ming", "lang": "uz"}
{"audio": "audio/coffee_01.ogg", "text": "coffee three dollars", "lang": "en"}
```

Labelling rules (both sides are normalized before scoring: lowercase, `o‘ / oʻ / o'` → `o'`,
punctuation removed — so you don't need to be careful about those):

- Write numbers **as words, the way they were spoken** ("yigirma besh ming", not "25 000"):
  the models output words too, and WER compares words.
- Latin Uzbek script; keep the speaker's own words (dialect, Russian loanwords) — don't fix them.
- No timestamps, no speaker names, no notes in `text`.

## Run

```bash
make stt-models                                    # once: download + convert the models
make stt-benchmark                                 # all configurations → Markdown table
make stt-benchmark args="--sweep -0.3,-0.4,-0.5,-0.6,-0.7,-0.8,-1.0"   # tune the threshold
make stt-benchmark args="--per-sample --limit 10"  # see every transcript
```

Groq runs only with `GROQ_API_KEY` set; configurations without their model / key are skipped
with a note. The cascade row is replayed from the two single-model runs with the worker's own
decision code, so the sweep costs no extra transcription. Copy the table into the README.
