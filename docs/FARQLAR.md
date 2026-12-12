# Farqlar jadvali: TZ va hozirgi bot

Asos: `docs/TZ.pdf`, `UPGRADE.md`, `SPEC.md` va hozirgi kod (commit `b84915b`, 169 test o'tadi, 36 tool).
Belgilar: ✅ bor, 🟡 qisman, ❌ yo'q.

## A. Poydevor

| Band | Holat | Hozir botda | Nima qilinadi |
|---|---|---|---|
| A1 PostgreSQL + pgvector (§14) | ❌ | SQLite, SQL faqat `db/` da, o'z migratsiya tizimi | Postgres + pgvector servisi, Alembic. SQL qo'lda yozilganicha qoladi, ORM qo'shilmaydi. Ko'chirish skripti ID'larni saqlaydi, sonlar va summalarni solishtiradi, mos kelmasa to'xtaydi |
| A2 Provayder abstraksiyasi (§14) | 🟡 | Ovozda interfeys bor (`Transcriber`), agent sikli to'g'ridan-to'g'ri Anthropic'ga yozilgan | `LLMProvider`, `Embedder`, `Transcriber`; Anthropic va OpenAI adapterlari; `LLM_PROVIDER`, `LLM_MODEL`. `CLAUDE_MODEL` ham ishlayveradi |
| A3 Eslatma navbati (§15) | 🟡 | Eslatmalar xotirada emas, bazada. Restartda yo'qolmaydi, xatoda keyingi daqiqada qayta uriniladi | `jobs` jadvali: urinishlar soni, oxirgi xato, `idempotency_key`, urinishlar orasida kutish. Alohida `worker` konteyneri |
| A4 Tasdiqlash (§9, §15) | 🟡 | `pending_actions` faqat o'chirish uchun; moliya yozuvi darhol saqlanadi | Istalgan amal uchun umumlashtiriladi, uchta tugma, "↩️ Bekor qilish". Yozib "ha" deyish ham ishlaydi |
| A5 Audit log (§15) | 🟡 | Faqat konteyner logi | `audit_log` jadvali, xatoda `OWNER_ID` ga xabar (bir xil xato takrorlansa, soatiga bir marta) |
| A6 Xabarlar arxivi (§3) | ❌ | Faqat oxirgi 12 almashinuv saqlanadi | `message_archive` + embedding. Karta raqami va parolga o'xshash matn saqlashdan oldin yashiriladi |
| A7 Normalizatsiya (§3) | 🟡 | Model o'zi tushunadi, lekin qidiruv kirillchani lotincha yozuv bilan solishtira olmaydi | Kirill → lotin, qisqartmalar lug'ati, `language` sozlamasi. Modelga asl matn ham boradi |
| A8 Modullik (§0) | 🟡 | Qatlamlar ajratilgan, modullar yo'q; 36 tool hammasi doim yuboriladi | `modules/`: har modul o'z toollari, handlerlari va joblari bilan; foydalanuvchi bo'yicha yoqish; intent bo'yicha modul tanlash |

## B. Smart Memory

| Band | Holat | Hozir botda | Nima qilinadi |
|---|---|---|---|
| Doimiy xotira, qarorlar tarixi (§4) | ❌ | Yo'q | `memory_items`, `superseded_by`, holat `taklif` / `tasdiqlangan` |
| Profil (§1–2) | ❌ | Yo'q | Seed faqat mijozning ID'siga. Sony FX30 va Tamron kabi aniq texnika `equipment` bilan bog'lanadi; "kabi" deb yozilganlari `taklif` bo'ladi |
| "Eslab qol / o'zgartir / unut", `/memory`, eksport | ❌ | Yo'q | Toollar, `/memory` sahifasi, eksport |
| "Topilmasa to'qimasin" (§3) | 🟡 | Promptda qoida bor | Gibrid qidiruv manba va sana bilan; bo'sh natija "topilmadi" deb qaytadi |
| Texnika va dasturlar bo'yicha savollar (§2) | 🟡 | Prompt mavzudan tashqari savolni qaytaradi | Qoida o'zgaradi: kamera, S-Log, Premiere, matn va til savollariga javob beradi |

## C. Loyihalar v2

| Band | Holat | Hozir botda | Nima qilinadi |
|---|---|---|---|
| Loyiha ro'yxati (§5) | 🟡 | Mijoz, narx, deadline, holat, izoh bor | Reja video soni, boshlanish sanasi, aloqa |
| Video kartalar, reja/fakt (§5) | ❌ | Loyiha = bitta s'yomka | `content_items`; har eski loyihaga bitta karta |
| Sozlanadigan statuslar (§5) | 🟡 | 7 ta qat'iy holat, tarixi bor | `statuses` jadvali, eski tarix saqlanadi (moslik pastda) |
| Brendlar (§6) | ❌ | Yo'q | `brands`, `requires_fact_check`, aralashmaslik testi |
| Tuzatishlar (§5) | 🟡 | Faqat "tuzatish" holati | `revisions` |
| Yuklama, kechikish, tasdiq kutayotganlar | 🟡 | Jadval va deadline bor | Video darajasida ko'rinish |
| Ustuvorlik, taqsimlash, vaqt hisobi | ❌ | Yo'q | Tavsiya sababi bilan; reja tasdiqdan keyin saqlanadi; `time_entries` |
| Kontent yordamchisi va kalendar (§6) | ❌ | Yo'q | Hook/Body/CTA, 4 yondashuv, kontent kalendari |

Holatlar mosligi: yangi → Reja, s'yomka kutilmoqda → Suratga olish, montajda → Montaj, mijoz ko'ryapti → Mijozga yuborildi, tuzatish → Tuzatish, topshirildi → Yakunlandi. "Bekor qilindi" TZ ro'yxatida yo'q, lekin saqlanadi: qarz hisobi unga tayanadi.

## D. Moliya v2

| Band | Holat | Hozir botda | Nima qilinadi |
|---|---|---|---|
| Yozuv turlari (§9) | 🟡 | Kirim, chiqim, mijoz qarzi | Yana: qarz berildi/qaytdi, kutilayotgan to'lov, jamg'arma. Sof foydaga faqat daromad va xarajat kiradi |
| UZS / USD, tarixiy kurs (§9) | ❌ | Faqat so'm | Butun son (so'm / sent), kurs yozuv sanasi bilan saqlanadi |
| O'z kategoriyalari | ❌ | 8 ta qat'iy toifa | `finance_categories`, TZ toifalari qo'shiladi |
| Saqlashdan oldin tasdiq | ❌ | Darhol saqlaydi | Tasdiq kartasi; bitta xabardagi bir nechta yozuv bitta kartada |
| Loyiha foydasi | ✅ | Bor | Valyutaga moslanadi |
| Tahrir, o'chirish, filtr, eksport | 🟡 | Excel, davr hisoboti, tahrir bor | Filtrlar va CSV |
| Oylik hisobot | 🟡 | Kirim, chiqim, top mijozlar, grafik | To'lanmaganlar, valyutalar alohida va UZS'da jami |

## E. Vazifalar va hisobotlar

| Band | Holat | Hozir botda | Nima qilinadi |
|---|---|---|---|
| Vazifa maydonlari (§8) | 🟡 | Nomi, sana, loyiha, bajarildi | Vaqt, ustuvorlik, izoh, bekor qilish, ko'chirish |
| Takrorlanish | ❌ | Yo'q | RRULE |
| Eslatma tugmalari | ❌ | Tugmasiz matn | Bajarildi / Keyinga / Tahrirlash |
| Uchrashuvlar (§8) | ❌ | Faqat s'yomkalar | `events` jadvali. UPGRADE.md'da alohida yozilmagan, lekin TZ talab qiladi va Google Calendar'ga ham kerak |
| Ertalabki brif | ✅ | Bor | Video kartalar va kechikishlar |
| Kechki hisobot | ❌ | Faqat s'yomka oldi checklist | Yangi; checklist ham qoladi |
| Haftalik va oylik hisobot | 🟡 | Faqat pul | Loyiha, video, kechikish, maqsadlar |
| Pastki menyu (§12) | ❌ | Buyruqlar | 9 tugma, eski buyruqlar qoladi |

## F. O'qish (§10)

Hammasi ❌: so'zlar va SM-2, mini-test, IELTS rejasi, kitoblar, maqsad va odatlar yangidan yoziladi.

## G. Hujjat, ovoz, integratsiya

| Band | Holat | Hozir botda | Nima qilinadi |
|---|---|---|---|
| PDF / DOCX (§3) | ❌ | Faqat rasm qabul qiladi | Xulosa, indekslash, ichidan qidirish |
| Rasm tahlili (§3) | 🟡 | Chek o'qiydi | Dizayn va matn tahlili |
| Tarjima va matn (§7) | 🟡 | Prompt faqat buyurtma ishlariga qaratilgan | Prompt qoidalari |
| Backup (§15) | 🟡 | Qo'lda skript, 14 nusxa | `pg_dump`, kunlik avtomatik, `/backup`. **2-bosqichga ko'chadi**: Postgres'ga o'tgan kuni eski skript ishlamaydi |
| `/export` JSON/CSV, `/delete` (§15) | 🟡 | Excel bor | JSON, CSV; `/delete` tasdiq bilan |
| Ovozli javob (§3) | ❌ | Yo'q | Sozlamada yoqiladi; o'zbekcha sifati avval sinaladi |
| Google Calendar (§8, §14) | ❌ | Yo'q | Doimiy server va HTTPS domen kerak |
| Rasm tahrirlash (§6) | ❌ | Yo'q | Pillow; shrift faylini siz berasiz |
| Faqat ruxsat berilganlar (§15) | ✅ | `ALLOWED_USERS` | O'zgarmaydi |

## TZ'da bor, UPGRADE.md'da yo'q

- Uchrashuvlar: E bosqichiga qo'shildi.
- Inglizcha suhbat mashqi (§10): F bosqichiga qo'shildi.
- Dashboard, qo'shimcha agentlar (§16, 5-bosqich): kiritilmadi.
- §13 da 10 ta emas, 8 ta test buyrug'i bor. Evalda qolgan 2 tasi §4 va §5 misollaridan olinadi.

## Oldingi qarorlardan o'zgaradiganlari

- "Faqat so'm" → so'm va dollar.
- Harajat va to'lov darhol saqlanardi → endi avval tasdiq.
- Boshqa xabar yozilsa, kutayotgan tasdiq bekor bo'lardi → o'chirishda shunday qoladi, moliya kartasi esa tugma bosilguncha turadi.

## Cheklovlar

- "Ikki marta yuborilmaydi" 100% kafolatlanmaydi: Telegram xabarni olib, javobi bizga yetmasa, yuborilgan-yuborilmaganini bilib bo'lmaydi. Bunday kam holatda eslatma yo'qolgandan ko'ra takrorlangani tanlanadi.
- Server butunlay o'chiq bo'lsa, eslatma u yonganda boradi. `worker` faqat bot konteyneri to'xtagan holatdan himoya qiladi.
- Anthropic'da embedding xizmati yo'q. OpenAI ishlatiladi, hozir esa u hisobda pul yo'q. Pul tushguncha qidiruv kalit so'z bilan ishlaydi, embeddinglar navbatda turib, keyin to'ldiriladi.
