# Videograf AI yordamchi

Videograflar uchun Telegram bot. Forma ham, menyu ham yo'q: oddiy gapirasiz, bot yozib boradi.

> "Aziz akaning to'yi 20-dekabr, 5 mln, 1.5 mln avans berdi"
> "Bugun taksiga 45 ming ketdi"
> "Kim menga qarz?"

Matn, ovozli xabar va chek rasmini tushunadi. O'zi ertalabki brif, s'yomka checklisti, eslatmalar va hisobotlar yuboradi.

## 1. Kalitlarni olish

| Kalit | Qayerdan | Kerakmi |
|---|---|---|
| `TELEGRAM_TOKEN` | Telegram'da [@BotFather](https://t.me/BotFather): `/newbot`, nom, keyin `bot` bilan tugaydigan username | Ha |
| `ANTHROPIC_API_KEY` | [Claude Console](https://platform.claude.com/), API keys bo'limi. Hisobga pul solinishi kerak | Ha |
| `OPENAI_API_KEY` | [OpenAI Platform](https://platform.openai.com/api-keys) | Faqat ovozli xabarlar uchun |

Kalit parol bilan teng. Uni hech kimga yubormang va internetga qo'ymang. Ikkala saytda ham oylik xarajat limitini qo'yib qo'ying.

## 2. Sozlash

```bash
cp .env.example .env
```

`.env` faylni ochib, to'ldiring:

| O'zgaruvchi | Ma'nosi |
|---|---|
| `TELEGRAM_TOKEN`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | Yuqoridagi kalitlar |
| `ALLOWED_USERS` | Botdan foydalana oladigan Telegram ID'lar, vergul bilan: `111,222` |
| `CLAUDE_MODEL` | Claude modeli. O'zgartirish shart emas |
| `TRANSCRIBE_MODEL` | Ovozni matnga aylantiradigan OpenAI modeli. O'zgartirish shart emas |
| `DEFAULT_TZ` | Yangi foydalanuvchining vaqt zonasi |
| `DB_PATH` | Baza fayli. Docker'da e'tiborga olinmaydi |

**`ALLOWED_USERS` ni albatta to'ldiring.** Bo'sh bo'lsa, botni topgan har kim sizning hisobingizdan foydalanadi. ID'ingizni bilmasangiz, vaqtincha `ALLOWED_USERS=1` deb yozing, botni ishga tushirib, unga xabar yuboring: u ID'ingizni aytadi.

## 3. Kompyuterda ishga tushirish

[Docker](https://docs.docker.com/get-started/get-docker/) bilan:

```bash
docker compose up -d --build     # ishga tushirish
docker compose logs -f bot       # loglarni ko'rish (chiqish: Ctrl+C)
docker compose stop              # to'xtatish
```

Yoki Docker'siz, [uv](https://docs.astral.sh/uv/getting-started/installation/) bilan:

```bash
uv run python -m bot
```

Botga Telegram'da `/start` yozing.

Bu ikki usulning bazasi alohida: Docker'da `data` nomli volume, uv bilan `data/bot.db` fayli.

## 4. Serverga qo'yish

Eslatmalar doim kelishi uchun bot o'chmaydigan kompyuterda turishi kerak. Ubuntu o'rnatilgan oddiy VPS kifoya. Domen va ochiq port kerak emas.

1. Serverga [Docker o'rnating](https://docs.docker.com/engine/install/ubuntu/).
2. O'z kompyuteringizda loyiha papkasidan fayllarni yuboring (`user@server` o'rniga o'zingiznikini yozing):

   ```bash
   rsync -av --exclude .venv --exclude .git --exclude data ./ user@server:videograf-bot/
   ```

   `.env` ham shu bilan boradi.
3. **Kompyuterdagi botni to'xtating.** Bitta token bilan bir vaqtda faqat bitta bot ishlaydi.
4. Serverda:

   ```bash
   cd videograf-bot
   chmod 600 .env
   docker compose up -d --build
   docker compose logs -f bot
   ```

Server qayta yonsa, bot o'zi ishga tushadi. Kodni yangilash uchun 2-qadam va `docker compose up -d --build` ni takrorlang, ma'lumotlar saqlanib qoladi.

## 5. Zaxira nusxa

Barcha ma'lumot bitta bazada. Nusxa olish (bot ishlab turganda ham mumkin):

```bash
docker compose exec bot python -m scripts.backup
docker compose cp bot:/app/data/backups ./backups     # o'zingizga ko'chirib olish
```

Oxirgi 14 ta nusxa saqlanadi. Server buzilsa, ichidagi nusxalar ham yo'qoladi, shuning uchun ularni vaqti-vaqti bilan boshqa joyga ko'chiring.

Serverda har kecha soat 3 da avtomatik olish uchun `crontab -e` ga qo'shing:

```
0 3 * * * cd ~/videograf-bot && docker compose exec -T bot python -m scripts.backup
```

Nusxadan tiklash yoki ma'lumotni boshqa kompyuterdan ko'chirish (`nusxa.db` o'rniga fayl nomini yozing):

```bash
docker compose stop bot
docker compose cp ./nusxa.db bot:/app/data/nusxa.db
docker compose run --rm bot python -m scripts.backup restore data/nusxa.db
docker compose start bot
```

Tiklashdan oldingi holatning nusxasi ham `backups` ichida qoladi.

**`docker compose down -v` ni ishlatmang:** `-v` barcha ma'lumotni va ichidagi nusxalarni o'chiradi.

Docker'siz: `uv run python -m scripts.backup` va `uv run python -m scripts.backup restore FAYL`.

## 6. Muammo bo'lsa

Avval loglarga qarang: `docker compose logs --tail 50 bot`

| Belgi | Sabab va yechim |
|---|---|
| `TELEGRAM_TOKEN noto'g'ri` | Tokenni BotFather'dan qayta nusxalang |
| `.env faylda to'ldirilmagan` | Ko'rsatilgan qatorni to'ldiring |
| `Conflict: terminated by other getUpdates request` | Shu token bilan boshqa joyda ham bot ishlayapti, birini to'xtating |
| "Bu shaxsiy bot" | ID'ingizni `ALLOWED_USERS` ga qo'shing |
| "Claude API kaliti ishlamayapti" | `ANTHROPIC_API_KEY` ni tekshiring |
| "AI xizmatida vaqtinchalik xato" qayta-qayta chiqsa | Aniq sabab logda. Hisobda pul tugagan bo'lishi ham mumkin |
| "Ovozli xabarlar hali sozlanmagan" | `OPENAI_API_KEY` ni kiriting |

`.env` o'zgargandan keyin `docker compose up -d` ni qayta bering.

## 7. Maxfiylik

Mijozlar va pul haqidagi yozuvlar sizning bazangizda turadi. Lekin har bir xabar va unga kerakli yozuvlar javob olish uchun Anthropic'ka, ovozli xabarlar esa OpenAI'ga yuboriladi. `/bugun`, `/qarzlar` kabi buyruqlar ularga hech narsa yubormaydi.

## 8. Dasturchilar uchun

```bash
uv sync
uv run pytest
```

| Papka | Vazifasi |
|---|---|
| `services/` | Biznes logika. Telegram va Claude'ga bog'liq emas |
| `db/` | Barcha SQL va migratsiyalar. Yangi migratsiya: `db/migrations/002_nomi.sql` |
| `agent/` | Prompt, agent sikli, tool'lar, ovozni matnga aylantirish |
| `bot/` | Telegram handlerlari va matnlar |
| `scheduler/` | Avtomatik xabarlar |
| `reports/` | Grafik va Excel |
| `scripts/` | Zaxira nusxa |

Ovoz uchun boshqa provayderga o'tish: `agent/speech.py` da `Transcriber` ga mos klass yozib, `make_transcriber()` da tanlang.
