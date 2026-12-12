# Botni yangilash: TZ bo'yicha qo'shimchalar

Bot `SPEC.md` (1-versiya) asosida allaqachon qurilgan va ishlayapti. Mijoz batafsil texnik topshiriq yubordi: `docs/TZ.pdf`. Vazifa — **mavjud botni TZ'ga yetkazish**, uni noldan qayta yozish emas.

## Asosiy qoidalar

1. **Avval mavjud kodni o'rgan.** TZ.pdf va SPEC.md ni o'qi, keyin kodni ko'rib chiq va **farqlar jadvalini** tuz: TZ bandi → botda bor / qisman / yo'q → nima qilinadi. Menga ko'rsat va tasdiqlashimni kut.
2. **Mavjud funksiyalar buzilmasin.** Harajatlar, mijozlar, to'lovlar, qarzlar, s'yomka kalendari, montaj holati, texnika, fayllar, shablonlar, hisobotlar, ovoz, chek rasmi, ertalabki brif, s'yomka oldi checklist — hammasi ishlashda davom etadi. TZ'da yo'q bo'lsa ham olib tashlama.
3. **Ma'lumot yo'qolmasin.** Har bir sxema o'zgarishi — migratsiya orqali, eski ma'lumotlar yangi tuzilmaga ko'chiriladi. Migratsiyadan oldin avtomatik backup. Migratsiyadan keyin yozuvlar soni va summalar oldingisi bilan solishtiriladi.
4. **Eski testlar o'tishda davom etadi**, har bir yangi funksiya uchun yangi testlar.
5. Bosqichma-bosqich ishla, har bosqich oxirida to'xtab natijani va testlarni ko'rsat.

---

## A. Poydevor o'zgarishlari

**A1. PostgreSQL + pgvector'ga ko'chish** (TZ §14). Semantic search, ishonchli backup va kelajakdagi o'sish uchun. SQLite'dagi barcha ma'lumotni ko'chiradigan skript, Alembic migratsiyalar, Docker Compose'ga `postgres` servisi. *(Agar farqlar jadvalida buning o'rniga boshqa yechim taklif qilsang — sababini yoz.)*

**A2. LLM provayder abstraksiyasi** (TZ §14: "modelni almashtirish imkoniyati"). `LLMProvider` interfeysi, Anthropic (hozirgi) va OpenAI adapterlari; `.env` da `LLM_PROVIDER`, `LLM_MODEL`. Embeddings va speech-to-text ham shunday abstraksiya orqali.

**A3. Ishonchli eslatmalar navbati** (TZ §15). Agar eslatmalar hozir xotirada (APScheduler in-memory) tursa — DB'dagi `jobs` jadvaliga o'tkaz: `run_at`, `status`, `attempts`, `last_error`, `idempotency_key`. Bot restart bo'lsa yo'qolmaydi, xato bo'lsa qayta uriniladi, ikki marta yuborilmaydi.

**A4. Tasdiqlash infratuzilmasi** (TZ §15). `pending_actions` jadvali + inline tugmalar (`✅ Saqlash` `✏️ Tahrirlash` `❌ Bekor`). Restartdan keyin ham tugmalar ishlaydi. Siyosat:
- Moliya yozuvlari, o'chirish, kalendar tadbirini bekor qilish, tashqi tizimga yozish → **oldin tasdiq**
- Vazifa, g'oya, status o'zgarishi → darhol saqlanadi + `↩️ Bekor qilish` tugmasi

**A5. Audit log** — har bir muhim amal (tur, vaqt, natija), xatolarda egaga (`OWNER_ID`) xabar.

**A6. Xabarlar arxivi** — barcha kiruvchi xabarlar (matn, transkripsiya) embedding bilan saqlanadi, "oldingi suhbatda nima degandik" uchun qidiriladi.

**A7. Kiritish normalizatsiyasi** (TZ §3) — kirill → lotin, keng tarqalgan qisqartmalar, ruscha/inglizcha xabarlar. Javob tili foydalanuvchi sozlamasiga qarab.

**A8. Modullik** (TZ §0) — funksiyalarni modullarga ajrat (har biri o'z toollari, handlerlari, joblari bilan); har bir foydalanuvchida modullar alohida yoqiladi/o'chiriladi. Agent faqat yoqilgan modullarning toollarini oladi. Toollar 30 dan oshsa — avval intent bo'yicha kerakli modullarni tanlash.

---

## B. Smart Memory (TZ §4) — yangi modul

- `memory_items`: kategoriya (`profil`, `loyiha`, `mijoz`, `qaror`, `g'oya`, `maqsad`, `texnika`, `moliya`), matn, bog'langan loyiha/mijoz, holat (`taklif` / `tasdiqlangan`), manba xabar, embedding, `superseded_by` (eski qaror o'chirilmaydi, yangisi bilan almashtiriladi).
- **Seed:** TZ §1–2 dagi profil — kasb, Sony FX30, Tamron 28–75, V60/V90 kartalar, DJI Mic Mini / Lark 2, Nanlite / Amaran Ace 25 / Godox 120, cage, tripod, FeelWorld 568, Premiere / AE / CapCut / VN, Canva, Runway / Luma, Google Drive / Yandex Disk, iPhone, til afzalliklari, mijozlar (Dr Avis, Sklado, bakery), dizayn afzalliklari (9:16 cover, Helvetica uslubi, Sklado — ko'k-oq minimal premium, yuzni o'zgartirmaslik). Mavjud `equipment` jadvalidagi ma'lumotlar bilan bog'lanadi, takrorlanmaydi.
- Bot uzoq muddatli faktni sezsa — "Eslab qolaymi?" tugmasi; tasdiqsiz doimiy saqlamaydi. Parol, karta raqami kabi maxfiy ma'lumotni umuman saqlamaydi.
- "Eslab qol / o'zgartir / unut", `/memory` (kategoriyalar bo'yicha ko'rish, tahrir, o'chirish), eksport.
- Qidiruv: kalit so'z + semantic gibrid, natijada manba va sana. **Topilmasa — "topilmadi" deydi, to'qimaydi.**
- System promptga har safar qisqa profil xulosasi va faol loyihalar ro'yxati qo'shiladi.

---

## C. Loyihalar v2 (TZ §5–6)

Hozir loyiha = bitta s'yomka. TZ'da bitta loyiha ichida ko'p video bor ("Dr Avis: dekabrda 15 ta Reels").

- **`brands`** — ohang, ranglar, shriftlar, formatlar, "qilma" ro'yxati, `requires_fact_check` (klinika uchun). Kontent yozishda brend konteksti avtomatik ulanadi, **brendlar aralashmaydi** (testla).
- **`content_items` (video kartalar)** — loyiha ichida: mavzu, format, platforma, ssenariy, suratga olish sanasi, nashr sanasi, holat, yuborilgan sana, tasdiq holati, mas'ul, natija. Mavjud loyihalar migratsiyada bittadan video kartaga ega bo'ladi; holati ko'chiriladi.
- **Loyihaga qo'shimcha maydonlar:** reja bo'yicha video soni, boshlanish sanasi, aloqa. Reja va fakt: "15 reja, 9 tayyor, 6 qoldi".
- **Sozlanadigan statuslar** — default: G'oya → Reja → Ssenariy → Suratga olish → Montaj → Tekshiruv → Mijozga yuborildi → Tuzatish → Yakunlandi. Eski holatlar yangilariga moslab ko'chiriladi. `status_history` saqlanib qoladi.
- **`revisions`** — mijoz tuzatishlari: nima, kim so'radi, qachon, bajarildimi.
- **Yuklama ko'rinishi:** bugun/hafta qaysi videolar, qaysi loyiha kechikyapti, qaysilar mijoz tasdig'ini kutyapti.
- **Ustuvorlik tavsiyasi** — deadline, qolgan hajm, mijoz bo'yicha, sabablari bilan; qaror foydalanuvchiniki.
- **Taqsimlash:** "qolgan 7 tasini taqsimlab ber" → sanalar bilan reja taklifi, tasdiqdan keyin saqlanadi.
- **Vaqt hisobi** — "montajni boshladim / tugatdim" → `time_entries`; "eng ko'p vaqt qaysi ishga ketdi?" savoliga javob.
- **Kontent yordamchisi:** Hook / Body / CTA / caption / sarlavha; bir mavzuga 4 yondashuv (sodda, ekspert, hissiy, sotuvga yo'naltirilgan); kontent kalendari. `requires_fact_check` brendlarda tibbiy da'volar `⚠️ mutaxassis tasdiqlashi kerak` deb belgilanadi.

---

## D. Moliya v2 (TZ §9)

- Yozuv turlari: `daromad`, `xarajat`, `qarz_berildi`, `qarz_qaytdi`, `kutilayotgan_tolov`, `jamgarma`. Mavjud harajatlar va to'lovlar shu tuzilmaga ko'chiriladi; mijoz qarzi (loyiha narxi − to'lovlar) avvalgidek hisoblanadi.
- **Valyuta:** UZS va USD. Summa butun sonda (so'm / sent). Har bir yozuvda `fx_rate`, `fx_rate_date`, `fx_source` — kurs O'zbekiston Markaziy banki (cbu.uz) API'sidan, yozuv sanasidagi. Eski yozuvlar kursi o'zgarmaydi.
- To'lov usuli, foydalanuvchi qo'sha oladigan kategoriyalar.
- **Saqlashdan oldin tasdiq kartasi** (A4). Summa, valyuta, sana yoki kategoriya noaniq bo'lsa — so'raydi.
- Kutilayotgan to'lovga eslatma ("kelasi juma eslat").
- Oy/kategoriya/loyiha bo'yicha filtr; mavjud Excel eksportga **CSV** qo'shiladi.
- Oylik hisobotga: mijozlar kesimida tushum, to'lanmaganlar, valyutalar alohida va UZS'dagi jami.

---

## E. Vazifalar va hisobotlar v2 (TZ §8, §11–12)

- Vazifalarga: ustuvorlik, loyihaga bog'lash, **takrorlanish** (RRULE), ko'chirish, bekor qilish.
- Eslatma xabarida tugmalar: `✅ Bajarildi` `⏰ Keyinga` (15 daq / 1 soat / ertaga) `✏️ Tahrirlash`.
- **Kechki hisobot** (yangi): bajarildi / qoldi / ertangi muhim ishlar. Ertalabki brifga bugungi video kartalar va kechikishlar qo'shiladi.
- **Haftalik hisobot** kengayadi: loyihalar progressi, video soni, kechikishlar, kirim/chiqim, keyingi hafta rejasi.
- **Oylik hisobot** kengayadi: mijozlar kesimida tushum, loyiha natijalari, maqsadlar progressi, xulosalar.
- **Pastki menyu** (TZ §12): 💬 AI suhbat · 📅 Bugungi reja · 🎬 Loyihalar · 💡 Kontent · 💰 Moliya · 📚 O'qish · 🧠 Xotira · 📊 Hisobot · ⚙️ Sozlamalar. Mavjud buyruqlar ishlashda qoladi.

---

## F. O'qish moduli (TZ §10) — yangi

- Har kuni 5–10 ta so'z (tarjima, misol, talaffuz) — belgilangan vaqtda o'zi yuboradi.
- Takrorlash SM-2 algoritmi bo'yicha, chatda mini-test (tugmalar bilan).
- IELTS 6.5 haftalik rejasi (vocabulary, reading, listening, writing, speaking).
- Kitoblar: ro'yxat, progress, qaydlar. Maqsadlar va odatlar kuzatuvi.
- Ohang — tanqidsiz, real keyingi qadam.

---

## G. Hujjatlar, ovoz, integratsiyalar

- **Hujjatlar** (TZ §3): PDF / DOCX qabul qilish → qisqa xulosa, chunklarga bo'lib embedding bilan indekslash, keyin savol berilsa ichidan topish.
- **Rasm:** mavjud chek o'qishdan tashqari — dizayn va matn tahlili.
- **Tarjima va matn** (TZ §7): uz ↔ ru ↔ en, mijozga xabar, sarlavha variantlari. Asosan system prompt qoidalari; ortiqcha bezak qo'shmaslik.
- **Backup / eksport** (TZ §15): kunlik avtomatik backup, `/backup`, `/export` (JSON / CSV).
- **Ovozli javob (TTS)** — ixtiyoriy, sozlamada yoqiladi.
- **Google Calendar** ikki tomonlama sinxron — OAuth callback uchun kichik web endpoint, sync token, dublikat va vaqt zonasi nazorati, ziddiyatda tasdiq. *Eng oxirida.*
- **Rasmni tahrirlash** ("9:16 qil", "shu rasmga yoz") — Pillow bilan o'lcham, kesish, matn qo'yish (shrift faylini foydalanuvchi beradi); yuzga hech qachon tegilmaydi. *Eng oxirida.*

---

## Bosqichlar tartibi

1. Farqlar jadvali → mening tasdiqim
2. **A** (poydevor) + ma'lumotlar migratsiyasi
3. **B** (Smart Memory) + xabarlar arxivi
4. **C** (Loyihalar v2 + kontent)
5. **D** (Moliya v2)
6. **E** (Vazifalar, hisobotlar, menyu)
7. **F** (O'qish)
8. **G** (hujjatlar, backup, TTS, Calendar, rasm tahrir)

## Testlar

- Eski testlar + har bir bosqich uchun yangilari (haqiqiy Postgres bilan).
- Migratsiya testi: eski SQLite nusxasidan ko'chirib, yozuvlar soni va summalar mosligini tekshirish.
- `evals/` — TZ §13 dagi 10 ta test buyrug'ini (va imlo xatoli, kirillcha, ruscha variantlarini) **real LLM** bilan test bazada yurgizib, bazaning kutilgan holatini tekshiradigan skript. Natija: o'tdi / o'tmadi va token sarfi.
- README'ni yangila: yangi `.env` o'zgaruvchilari, Postgres, migratsiya va backupdan tiklash.
