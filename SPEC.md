# Videograf AI Agent — Telegram bot (loyiha spetsifikatsiyasi)

Sen tajribali Python dasturchisan. Quyidagi spetsifikatsiya asosida production darajadagi Telegram botni qur. **Avval reja tuz va menga ko'rsat, men tasdiqlagandan keyin kod yozishni boshla.** Har bir bosqich oxirida testlarni ishga tushir.

---

## 1. Maqsad

Videograf (to'y, reklama, klip, korporativ s'yomkalar qiladigan odam) uchun shaxsiy AI yordamchi. U Telegram'da oddiy gapiradi — matn, **ovozli xabar** yoki **chek rasmi** yuboradi — agent esa tushunib, o'zi ma'lumotlarni yozadi, eslatadi, hisob-kitob qiladi.

Asosiy g'oya: foydalanuvchi hech qachon forma to'ldirmaydi, tugma bosib menyu kezmaydi. U shunchaki yozadi:

- *"Bugun taksiga 45 ming, xotira kartaga 180 ming ketdi"* → 2 ta harajat yoziladi
- *"Aziz akaning to'yi 20-dekabr, Chilonzor Navro'z to'yxonasi, 5 mln, 1.5 mln avans berdi"* → mijoz + loyiha + to'lov yaratiladi
- *"Azizning to'yi montajga tushdi"* → loyiha holati o'zgaradi
- *"Kim menga qarz?"* → qarzlar ro'yxati
- *"Bu oy qancha topdim?"* → hisobot

Bot **ko'p foydalanuvchili** bo'lsin: har bir Telegram foydalanuvchisining ma'lumotlari to'liq alohida (men ham, videograf ham ishlata olamiz).

Barcha bot javoblari **o'zbek tilida (lotin)**, qisqa va samimiy.

---

## 2. Texnologiyalar

- **Python 3.12+**
- **aiogram 3** — Telegram bot
- **Anthropic Python SDK** (`AsyncAnthropic`) — agentning "miyasi", tool use orqali. Model `.env` dan: `CLAUDE_MODEL`, default `claude-sonnet-5-5`
- **SQLite** (`aiosqlite` yoki sinxron sqlite3 + to'g'ri ehtiyotkorlik) — ma'lumotlar bazasi. Keyin Postgres'ga o'tish oson bo'lishi uchun SQL'ni bitta `db/` qatlamida saqla
- **APScheduler** (AsyncIOScheduler) — eslatmalar, ertalabki brif, hisobotlar
- **OpenAI transcription API** (`gpt-4o-transcribe`, `language="uz"`) — ovozni matnga. Provayder almashtiriladigan bo'lsin (interfeys orqali), chunki o'zbek tili sifatini sinab ko'rib, keyin boshqasiga o'tishim mumkin
- **matplotlib** — hisobot grafiklari (PNG)
- **openpyxl** — Excel eksport
- **python-dotenv** — sozlamalar
- **pytest** — testlar

`.env.example` fayl yarat: `TELEGRAM_TOKEN`, `ANTHROPIC_API_KEY`, `CLAUDE_MODEL`, `OPENAI_API_KEY`, `DB_PATH`, `DEFAULT_TZ=Asia/Tashkent`, `ALLOWED_USERS` (vergul bilan Telegram ID'lar; bo'sh bo'lsa hamma).

---

## 3. Funksiyalar

### 3.1 Daromad va mijozlar
- Mijoz: ism, telefon, izoh, yaratilgan sana
- Loyiha (buyurtma): mijoz, nomi, turi (`to'y`, `reklama`, `klip`, `tug'ilgan kun`, `korporativ`, `boshqa`), s'yomka sanasi/vaqti, joyi, narxi, deadline, izoh
- To'lovlar (kirim): loyihaga bog'langan, summa, sana, usul (naqd/karta/o'tkazma), izoh. Bir loyihaga bir nechta to'lov (avans, qolgani)
- Mijoz nomi bo'yicha qidirganda — o'sha mijozning **butun tarixi**: barcha loyihalari, to'lagan jami summasi, qarzi
- Agar foydalanuvchi mavjud mijoz nomini aytsa, yangi mijoz yaratma — mavjudini ishlat (noaniq bo'lsa, so'ra)

### 3.2 Harajatlar
- Summa, toifa (`transport`, `texnika`, `ijara`, `ovqat`, `reklama`, `aloqa`, `obuna/dastur`, `boshqa` — agent o'zi aniqlaydi), tavsif, sana, ixtiyoriy loyihaga bog'lash
- Loyihaga bog'langan harajatlar orqali har bir loyihaning **sof foydasi** hisoblanadi

### 3.3 S'yomka kalendari
- Loyihalarning s'yomka sana/vaqtlari asosida
- Bir kunga ikki s'yomka to'g'ri kelsa, yangi loyiha qo'shishda **ogohlantir**
- "Ertaga nima bor?", "Shu hafta jadvalim" kabi savollarga javob

### 3.4 Montaj holati
- Loyiha holatlari: `yangi` → `s'yomka kutilmoqda` → `montajda` → `mijoz ko'ryapti` → `tuzatish` → `topshirildi` (+ `bekor qilindi`)
- Har bir holat o'zgarishi tarixini saqla (qachon montajga tushdi, qachon topshirildi)
- Deadline yaqinlashsa (3 kun, 1 kun) va o'tib ketsa — eslatma

### 3.5 Qarzlar eslatmasi
- Qarz = loyiha narxi − to'lovlar yig'indisi (hisoblanadi, alohida saqlanmaydi)
- `/qarzlar` — barcha qarzdorlar, summalar, topshirilganiga necha kun bo'lgani
- **Mijozga yuborish uchun tayyor xushmuomala xabar** tuzib berish (foydalanuvchi uni forward qiladi)
- Loyiha topshirilganiga 7+ kun bo'lib, qarz qolgan bo'lsa — haftasiga ko'pi bilan 1 marta eslatma

### 3.6 Texnika ro'yxati
- Nomi, toifasi (kamera, linza, dron, stabilizator, mikrofon, yorug'lik, batareya, xotira karta, boshqa), seriya raqami, sotib olingan narxi, holati (`mavjud`, `ijaraga berilgan`, `ijaraga olingan`, `ta'mirda`), kimda, qaytarish sanasi
- Ijara qaytarish sanasi yaqinlashsa — eslatma
- **S'yomka oldi checklist**: s'yomkadan bir kun oldin kechqurun mavjud texnika ro'yxati + standart punktlar (batareyalarni zaryadlash, kartalarni bo'shatish, linzalarni tozalash) yuboriladi

### 3.7 Fayllar qayerda
- Loyiha bo'yicha: disk nomi (masalan "Samsung T7 #2"), papka yo'li, hajmi (GB), zaxira nusxa bormi, qachon o'chirish mumkin
- "Azizning to'yi qaysi diskda?" → javob
- O'chirish sanasi kelganda eslatma; zaxirasi yo'q topshirilmagan loyihalar haqida ogohlantirish

### 3.8 Hisobotlar
- Istalgan davr: kirim, chiqim, sof foyda, toifalar bo'yicha harajat, loyiha turlari bo'yicha daromad, eng ko'p to'lagan mijozlar
- `/hisobot` — joriy oy hisoboti + **grafik (PNG)**: kunlar/oylar bo'yicha kirim vs chiqim, harajat toifalari
- `/excel` — barcha ma'lumotlar Excel faylga (varaqlar: Loyihalar, To'lovlar, Harajatlar, Qarzlar, Texnika, Fayllar), sarlavhalar qalin, ustunlar kengligi moslangan, summalar raqam formatida
- Avtomatik: har dushanba 09:00 — haftalik qisqa hisobot; har oyning 1-kuni 10:00 — oylik hisobot grafigi bilan

### 3.9 Shablonlar
- Saqlanadigan matnlar: narxlar ro'yxati, shartnoma, mijozlarga tez-tez yoziladigan javoblar
- "Narxlarimni yubor" → shablon qaytariladi
- Shablonlarda o'zgaruvchilar: `{mijoz}`, `{sana}`, `{summa}`, `{qarz}` — agent loyiha ma'lumotlari bilan to'ldiradi

### 3.10 Vazifalar va eslatmalar
- Oddiy vazifalar (to-do): nomi, muddati, bajarildimi, ixtiyoriy loyihaga bog'lash
- Erkin eslatmalar: *"Ertaga soat 10 da Sardorga qo'ng'iroq qilishni eslat"* → aniq vaqtda xabar keladi

---

## 4. "Wow" funksiyalar (albatta bo'lsin)

1. **Ovozli xabar** → matnga → agent bajaradi. Javobda tushunilgan matnni qisqa ko'rsat: `🎙 "..."`
2. **Chek/kvitansiya rasmi** → Claude vision orqali summa, sana, nima ekanini o'qib harajat sifatida yozadi
3. **Ertalabki brif** (har kuni, default 08:00, foydalanuvchi o'zgartira oladi): bugungi s'yomkalar (vaqt, joy, mijoz telefoni), yaqin deadlinelar, bugungi vazifalar, qarzlar soni va jami summasi, ijara/fayl eslatmalari. Bo'sh kunlarda — juda qisqa xabar
4. **S'yomka oldi kechki checklist** (soat 20:00)
5. **Konflikt ogohlantirish** — bir kunga ikki s'yomka
6. **Tayyor qarz xabarlari** — forward qilishga tayyor
7. **Tabiiy savollar** — "eng ko'p pulni nimaga sarflayapman?", "o'tgan oyga nisbatan qanday?", "qaysi turdagi s'yomka ko'proq foyda beradi?"
8. **Xatoni tuzatish** — "yo'q, 45 emas 54 ming edi" yoki "oxirgisini o'chir" → oxirgi yozuvni tahrirlaydi/o'chiradi. Har bir yozuvdan keyin javobda ID va qisqa tasdiq ko'rsat; o'chirishdan oldin nima o'chishini aytib tasdiqlash so'ra

---

## 5. Agent arxitekturasi

### Tool-use sikli
- Har bir foydalanuvchi xabari → Claude'ga system prompt + suhbat tarixi + tools bilan yuboriladi
- `stop_reason == "tool_use"` bo'lsa → toolni bajarib, `tool_result` qaytarish, takrorlash (maksimum 10 iteratsiya)
- Bitta javobda bir nechta tool chaqiruvlari bo'lishi mumkin — hammasini bajar
- Tool xatolarini `is_error: true` bilan qaytar, agent o'zi tuzatsin
- Tools ro'yxati va system prompt uchun **prompt caching** (`cache_control`) ishlat — xarajat kamayadi
- Tool'lar fayl (grafik, Excel) qaytarishi mumkin — ularni "attachments" ro'yxatiga yig'ib, yakuniy javob bilan birga Telegram'ga yubor

### System prompt
Ichida bo'lsin: rol (videograf yordamchisi), bugungi sana va hafta kuni (o'zbekcha, foydalanuvchi vaqt zonasida), foydalanuvchi ismi, qoidalar:
- Pullar doim butun son, so'mda. "1.5 mln", "500 ming", "200k", "bir yarim million" → to'g'ri songa aylantir
- "Ertaga", "keyingi shanba", "20-dekabr" kabi sanalarni aniq sanaga aylantir
- Ma'lumot yetarli bo'lmasa — taxmin qilma, qisqa savol ber (lekin ikkinchi darajali maydonlar uchun so'rama)
- Javoblar qisqa, emoji kam va o'rinli, summalar `1 500 000 so'm` formatida
- Agent hech qachon ma'lumot o'ylab topmaydi — faqat tool natijalariga tayanadi

### Suhbat xotirasi
- Har foydalanuvchi uchun oxirgi ~12 almashinuv (foydalanuvchi matni + yakuniy javob) DB'da
- `/reset` — tarixni tozalash

### Tools (taxminiy ro'yxat — kerak bo'lsa yaxshila)
`add_expense`, `add_client`, `find_clients`, `create_project`, `update_project`, `set_project_status`, `find_projects`, `add_payment`, `get_debts`, `draft_debt_message`, `get_schedule`, `get_summary`, `make_report_chart`, `export_excel`, `add_equipment`, `update_equipment`, `list_equipment`, `get_shoot_checklist`, `add_file_record`, `find_files`, `save_template`, `get_template`, `list_templates`, `add_task`, `complete_task`, `list_tasks`, `set_reminder`, `update_record`, `delete_record`, `get_recent_records`, `update_settings` (brif vaqti, ism)

Har bir tool uchun aniq JSON schema va yaxshi `description` yoz — agent sifati shunga bog'liq. Har bir tool `user_id` ni faqat serverdan oladi (model bera olmaydi) — boshqa foydalanuvchi ma'lumotiga kirish imkonsiz bo'lsin.

---

## 6. Telegram buyruqlari

`/start` (salomlashish, ism so'rash, qisqa qo'llanma), `/bugun`, `/hafta`, `/qarzlar`, `/hisobot`, `/excel`, `/texnika`, `/yordam`, `/sozlamalar`, `/reset`

Buyruqlar ham agent orqali emas, to'g'ridan-to'g'ri (tez va arzon) ishlasin, lekin bir xil xizmat funksiyalaridan foydalansin (kod takrorlanmasin).

Agent ishlayotganda "typing..." holatini ko'rsat.

---

## 7. Talablar

- Vaqt zonasi: har foydalanuvchida (default `Asia/Tashkent`); barcha sanalar shu zonada
- Pullar — `INTEGER` (so'm), float ishlatma
- Kod tuzilmasi: `bot/` (handlerlar), `agent/` (prompt, sikl, tools), `services/` (biznes logika), `db/` (sxema, so'rovlar, migratsiyalar), `scheduler/`, `reports/`, `tests/`
- Biznes logika (`services/`) Telegram va Claude'dan mustaqil bo'lsin — shunda testlash oson
- Loglar: har bir tool chaqiruvi, xatolar, token sarfi
- Xatolar foydalanuvchiga tushunarli o'zbekcha xabar bilan; bot hech qachon jim qolib ketmasin
- `ALLOWED_USERS` tekshiruvi
- Telegram 4096 belgi chegarasi — uzun javoblarni bo'lib yubor
- Docker + `docker-compose.yml` (SQLite volume bilan) — serverga qo'yish uchun

---

## 8. Testlar

- `services/` dagi har bir funksiya uchun pytest testlar (vaqtinchalik SQLite bilan): harajat, loyiha, to'lov, qarz hisobi, konflikt aniqlash, hisobot raqamlari, foydalanuvchilar izolyatsiyasi
- Agent sikli uchun **soxta (mock) Anthropic client** bilan test: tool_use → tool_result → yakuniy javob ketma-ketligi to'g'ri ishlashi
- Scheduler funksiyalari (brif matni, checklist) uchun testlar — vaqtni qo'lda berib
- Excel va grafik fayllari haqiqatda yaratilib, ochilishini tekshir

---

## 9. Bosqichlar

1. Sxema + `services/` + testlar
2. Agent sikli + tools + mock test
3. Telegram bot (matn), buyruqlar
4. Ovoz va chek rasmi
5. Scheduler: brif, checklist, deadline/qarz/ijara/fayl eslatmalari, haftalik/oylik hisobot
6. Grafik va Excel
7. Docker, README (o'zbekcha: BotFather'dan token olish, API kalitlar, ishga tushirish, serverga qo'yish)

Har bosqichdan keyin to'xtab, nima qilinganini qisqa ayt va testlar natijasini ko'rsat.
