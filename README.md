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
| `OWNER_ID` | Bot egasining Telegram ID'si. `/backup` faqat unga ishlaydi |
| `POSTGRES_PASSWORD` | Baza paroli: faqat harf va raqam. Birinchi ishga tushirishdan oldin qo'ying, keyin o'zgartirish ta'sir qilmaydi |

**`ALLOWED_USERS` ni albatta to'ldiring.** Bo'sh bo'lsa, botni topgan har kim sizning hisobingizdan foydalanadi. ID'ingizni bilmasangiz, vaqtincha `ALLOWED_USERS=1` deb yozing, botni ishga tushirib, unga xabar yuboring: u ID'ingizni aytadi.

## 3. Kompyuterda ishga tushirish

[Docker](https://docs.docker.com/get-started/get-docker/) kerak:

```bash
docker compose up -d --build          # ishga tushirish
docker compose logs -f bot worker     # loglarni ko'rish (chiqish: Ctrl+C)
docker compose stop                   # to'xtatish
```

Uchta konteyner ishga tushadi: `postgres` (baza), `bot` (javob beradi) va `worker` (eslatma, brif, hisobot va kunlik zaxira nusxani o'zi yuboradi).

Botga Telegram'da `/start` yozing.

## 4. Serverga qo'yish

Eslatmalar doim kelishi uchun bot o'chmaydigan kompyuterda turishi kerak. Ubuntu o'rnatilgan oddiy VPS kifoya. Domen va ochiq port kerak emas.

Kerak: Ubuntu, 1 GB bo'sh xotira, 6 GB bo'sh disk. Bot serverdagi boshqa loyihalarga tegmaydi: port ochmaydi, o'z bazasi bilan keladi, xotirasi cheklangan.

**1. Bot hozir ishlab turgan kompyuterda** loyiha papkasida:

```bash
bash deploy/pack.sh
```

Ish stolida `videograf-server.tar.gz` paydo bo'ladi: ichida kod, `.env` va baza. **Shu paytdan bu kompyuterdagi bot to'xtaydi**, chunki bitta token bilan faqat bitta bot ishlaydi. Faylda kalitlar va mijozlar ma'lumoti bor: uni USB yoki AirDrop bilan o'tkazing, Telegram yoki GitHub orqali yubormang.

**2. Serverga kira oladigan kompyuterda** (`user@server` o'rniga o'zingiznikini yozing):

```bash
scp videograf-server.tar.gz user@server:
ssh user@server
```

**3. Serverda:**

```bash
tar -xzf videograf-server.tar.gz && cd videograf-bot
sudo bash deploy/install.sh --tekshir   # faqat tekshiradi
sudo bash deploy/install.sh             # o'rnatadi
```

Docker yo'q bo'lsa, skript shuni aytadi: `sudo bash deploy/install.sh --docker` uni ham o'rnatadi. Skript ma'lumotlarni ko'chiradi, har bir jadvaldagi yozuvlar soni va summalarni solishtiradi va faqat mos kelsa botni yoqadi.

**4.** `TAYYOR` chiqqach, ko'chirish faylini hamma joydan o'chiring: serverda `rm ~/videograf-server.tar.gz`, ikkala kompyuterda ham.

**Ko'chirishdan voz kechsangiz**, birinchi kompyuterda `docker compose start bot worker` bering. Serverdagi bot ishlab tursa, buni qilmang.

**Kodni yangilash:** `bash deploy/pack.sh --kod` faqat kodni yig'adi (`videograf-server-kod.tar.gz`). Uni serverga yuborib, o'sha joyda oching va `sudo bash deploy/install.sh` ni qayta bering. `.env` va ma'lumotlar saqlanib qoladi, baza tuzilishi o'zgarsa, oldin avtomatik nusxa olinadi.

Server qayta yonsa, bot o'zi ishga tushadi.

## 5. Zaxira nusxa

`worker` har kuni bir marta nusxa oladi, oxirgi 14 tasi saqlanadi. Qo'lda olish:

- Telegram'da `/backup` yozing (faqat `OWNER_ID` uchun), nusxa fayl bo'lib keladi. Yoki:
- ```bash
  docker compose exec bot python -m scripts.backup
  docker compose cp bot:/app/data/backups ./backups     # o'zingizga ko'chirib olish
  ```

Server buzilsa, ichidagi nusxalar ham yo'qoladi, shuning uchun ularni vaqti-vaqti bilan boshqa joyga ko'chiring. Nusxada barcha mijoz va pul yozuvlari bor, uni hech kimga bermang.

Nusxadan tiklash yoki ma'lumotni boshqa kompyuterdan ko'chirish (`nusxa.dump` o'rniga fayl nomini yozing):

```bash
docker compose stop bot worker
docker compose run --rm -v "$PWD:/nusxa:ro" bot python -m scripts.backup restore /nusxa/nusxa.dump
docker compose up -d
```

Tiklashdan oldingi holatning nusxasi ham `backups` ichida qoladi. Fayl buzuq bo'lsa, hozirgi ma'lumotga tegilmaydi.

**`docker compose down -v` ni ishlatmang:** `-v` barcha ma'lumotni va ichidagi nusxalarni o'chiradi.

### Eski (SQLite) versiyadan o'tish

Bir marta bajariladi. Eski baza `data/bot.db` faqat o'qiladi va joyida qoladi.

```bash
docker compose stop
docker compose build
docker compose run --rm bot python -m scripts.import_sqlite data/bot.db
docker compose up -d
```

Yozuvlar soni, summalar va har bir maydon eski baza bilan solishtiriladi. Farq chiqsa, hech narsa yozilmaydi.

## 6. Muammo bo'lsa

Avval loglarga qarang: `docker compose logs --tail 50 bot worker`

| Belgi | Sabab va yechim |
|---|---|
| `TELEGRAM_TOKEN noto'g'ri` | Tokenni BotFather'dan qayta nusxalang |
| `.env faylda to'ldirilmagan` | Ko'rsatilgan qatorni to'ldiring |
| `Conflict: terminated by other getUpdates request` | Shu token bilan boshqa joyda ham bot ishlayapti, birini to'xtating |
| "Bu shaxsiy bot" | ID'ingizni `ALLOWED_USERS` ga qo'shing |
| "Claude API kaliti ishlamayapti" | `ANTHROPIC_API_KEY` ni tekshiring |
| "AI xizmatida vaqtinchalik xato" qayta-qayta chiqsa | Aniq sabab logda. Hisobda pul tugagan bo'lishi ham mumkin |
| Bot javob beradi, lekin eslatmalar kelmaydi | `docker compose ps`: `worker` ishlab turganini tekshiring |
| `password authentication failed` | `POSTGRES_PASSWORD` birinchi ishga tushirishdan keyin o'zgartirilgan. Eski qiymatni qaytaring |
| "Ovozli xabarlar hali sozlanmagan" | `OPENAI_API_KEY` ni kiriting |

`.env` o'zgargandan keyin `docker compose up -d` ni qayta bering.

## 7. Maxfiylik

Mijozlar va pul haqidagi yozuvlar sizning bazangizda turadi. Lekin har bir xabar va unga kerakli yozuvlar javob olish uchun Anthropic'ka, ovozli xabarlar esa OpenAI'ga yuboriladi. `/bugun`, `/qarzlar` kabi buyruqlar ularga hech narsa yubormaydi.

## 8. Dasturchilar uchun

```bash
uv sync
uv run pytest     # Docker kerak: testlar o'ziga vaqtinchalik Postgres ochadi
```

Docker'siz ishga tushirish: `DATABASE_URL` ni `pgvector` o'rnatilgan PostgreSQL 17 ga yo'naltiring, keyin `uv run python -m bot` va `uv run python -m scheduler`. Testlarga tayyor baza berish: `TEST_DATABASE_URL` (superuser).

| Papka | Vazifasi |
|---|---|
| `services/` | Biznes logika. Telegram va Claude'ga bog'liq emas |
| `db/` | Barcha SQL va migratsiyalar. Yangi migratsiya: `uv run alembic revision -m nomi`, uni bot yonganda o'zi qo'llaydi |
| `agent/` | Prompt, agent sikli, tool'lar, ovozni matnga aylantirish |
| `bot/` | Telegram handlerlari va matnlar |
| `scheduler/` | Avtomatik xabarlar (`worker`). Navbat: `jobs` jadvali |
| `reports/` | Grafik va Excel |
| `scripts/` | Zaxira nusxa va eski bazadan ko'chirish |

Ovoz uchun boshqa provayderga o'tish: `agent/speech.py` da `Transcriber` ga mos klass yozib, `make_transcriber()` da tanlang.
