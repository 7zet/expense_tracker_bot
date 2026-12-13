# Telegram Mini App: botga web ilova qo'shish

Bot `SPEC.md` (1-versiya) va `UPGRADE.md` asosida qurilgan va ishlayapti. Vazifa: shu botning ichida ochiladigan **Telegram Mini App** qurish. Ilova botdagi ma'lumotlarni ko'rish va boshqarish uchun qulay vizual interfeys bo'ladi.

Bot va Mini App **bitta tizim**: bir xil baza, bir xil servis qatlami (`services/`) va bir xil validatsiya ishlatiladi. Botda yozilgan narsa ilovada ko'rinadi, ilovada o'zgartirilgan narsani bot biladi. Biznes logikani takrorlama: API endpointlari mavjud servis funksiyalarini chaqiradi.

## Ish tartibi

1. `SPEC.md`, `UPGRADE.md` va mavjud kodni o'rgan: modellar, servislar, modullar, statuslar, moliya turlari, valyuta, xotira, o'qish moduli.
2. Menga quyidagilarni ko'rsat va tasdiqlashimni kut: ekranlar xaritasi, API endpointlar ro'yxati, auth sxemasi, deploy rejasi va servislarda yetishmayotgan joylar (masalan, ro'yxatlar uchun pagination).
3. Bosqichma-bosqich ishla. Har bosqich oxirida to'xtab, skrinshotlar (light va dark rejim, 390px) va testlar natijasini ko'rsat.
4. Botning mavjud funksiyalari va testlari buzilmasin.

---

## 1. Texnologiyalar

| Qism | Tanlov | Sabab |
|---|---|---|
| Frontend | **React + Vite + TypeScript** (SPA) | Mini App statik fayl sifatida beriladi, SSR kerak emas |
| Telegram SDK | `@telegram-apps/sdk-react` (yoki `window.Telegram.WebApp`) | theme, BackButton, MainButton, haptics, viewport, safe area |
| Stil | Tailwind CSS, ranglar **Telegram themeParams** CSS o'zgaruvchilaridan | ilova Telegram'ning o'z ko'rinishida bo'lsin, light/dark avtomatik |
| Ma'lumot | TanStack Query | kesh, oyna fokusiga qaytganda refetch, optimistic update |
| Routing | react-router | `start_param` orqali kerakli ekranga ochilish |
| Grafiklar | Recharts | |
| Formalar | react-hook-form + zod | |
| API klient | `openapi-typescript` bilan FastAPI sxemasidan **generatsiya qilinadi** | backend va frontend turlari doim mos |
| Backend | **FastAPI**, mavjud loyiha ichida (`app/api/`) | mavjud servislar va DB qayta ishlatiladi |
| Deploy | Docker Compose'ga `api` servisi + **Caddy** (avtomatik HTTPS, statik frontend + `/api` proxy) | Telegram Mini App faqat HTTPS'da ishlaydi |
| Dev | `cloudflared` yoki `ngrok` tunnel + alohida test bot | |
| Testlar | pytest (API), vitest (frontend utilitalari), **Playwright** (e2e, soxta Telegram WebApp obyekti bilan) | |

`.env` ga qo'shiladi: `WEBAPP_URL`, `API_SESSION_SECRET`, `INITDATA_MAX_AGE`, `CORS_ORIGINS`.

---

## 2. Autentifikatsiya va xavfsizlik

- Frontend ochilganda `Telegram.WebApp.initData` (xom satr) ni `POST /api/auth/telegram` ga yuboradi.
- Server initData'ni **bot tokeni bilan HMAC-SHA256** orqali tekshiradi (Telegram hujjatidagi algoritm), `auth_date` ni `INITDATA_MAX_AGE` bilan solishtiradi, foydalanuvchini `ALLOWED_USERS` va `users` jadvalidan topadi va qisqa muddatli session token (JWT, ~12 soat) qaytaradi.
- `initDataUnsafe` ga **hech qachon** ishonma, u faqat UI uchun.
- Har bir endpoint `user_id` ni faqat tokendan oladi. Har bir so'rov servis qatlamida `user_id` bo'yicha filtrlanadi. **IDOR testlari** majburiy: A foydalanuvchi B ning loyihasi, yozuvi yoki xotirasini ID bo'yicha ham ololmasligi kerak.
- CORS faqat `WEBAPP_URL` uchun ochiq. Rate limit qo'yiladi. Har bir yozish amali mavjud `audit_log` ga tushadi.
- O'chirish va qaytarib bo'lmaydigan amallar oldidan `Telegram.WebApp.showConfirm`.
- Foydalanuvchida o'chirilgan modullarning ekranlari ham ko'rinmaydi.

---

## 3. Bot bilan bog'lanish

- `setChatMenuButton` orqali chat pastida **"📱 Ilova"** tugmasi.
- `/app` buyrug'i va `/start` xabarida ilovani ochish tugmasi.
- **Deep link'lar:** botning mavjud xabarlariga web_app tugmalari qo'shiladi va ular kerakli ekranni ochadi:
  - ertalabki brif → "Bugun" ekrani
  - loyiha haqidagi javob yoki eslatma → o'sha loyiha sahifasi
  - qarzlar ro'yxati → Moliya → Qarzlar
  - oylik hisobot → Hisobotlar
  - so'z takrorlash vaqti → Flashcards
- Ilovada amal bajarilganda bot chatiga alohida xabar yuborilmaydi. Istisno: foydalanuvchi o'zi so'ragan amallar, masalan "mijozga yuborish uchun xabar tayyorla".
- Ilovadan "Botga yozish" tugmasi chatga qaytaradi.

---

## 4. Ekranlar

Pastki tab bar: **Bugun · Loyihalar · Moliya · Kalendar · Ko'proq**. "Ko'proq" ichida: Mijozlar va brendlar, Xotira, O'qish, Texnika, Fayllar, Shablonlar, Hisobotlar, Sozlamalar.

### 4.1 Bugun (bosh sahifa)
- Bugungi s'yomkalar (vaqt, joy, mijoz telefoni bosilsa qo'ng'iroq), shu kungi video kartalar, vazifalar va deadline'lar.
- Ogohlantirish bloklari: kechikayotgan loyihalar, mijoz tasdig'ini kutayotganlar, bugun qaytariladigan ijara texnikasi, kutilayotgan to'lovlar.
- Oy bo'yicha qisqa raqamlar: daromad, xarajat, sof foyda, umumiy qarz.
- Tez qo'shish tugmasi (FAB): Vazifa · Xarajat · Daromad · G'oya · Video.

### 4.2 Loyihalar
- Ro'yxat: brend rangi bilan belgi, progress bar (reja/fakt: "9/15"), deadline, holat, qarz. Filtr va qidiruv.
- **Loyiha sahifasi** tablari:
  - **Videolar:** video kartalar **kanban** ko'rinishida, sozlanadigan statuslar bo'yicha. Mobil'da ustunlar gorizontal scroll qilinadi, karta status tanlovchi yoki uzoq bosib sudrash orqali ko'chiriladi. Ro'yxat ko'rinishi ham bor.
  - **Video karta:** mavzu, format, platforma, ssenariy (Hook/Body/CTA), sanalar, tasdiq holati, tuzatishlar ro'yxati (bajarildi belgisi bilan), status tarixi.
  - **Moliya:** narx, to'lovlar, bog'langan xarajatlar, **sof foyda**, qarz.
  - **Vaqt:** sarflangan vaqt (`time_entries`), boshlash/to'xtatish tugmasi.
  - **Fayllar:** qaysi disk, papka, zaxira bor-yo'qligi, o'chirish sanasi.
  - **Qarorlar:** shu loyihaga bog'langan xotira yozuvlari.
- Loyiha yaratish va tahrirlash formasi. Konflikt: bir kunga ikki s'yomka tushsa ogohlantiradi.

### 4.3 Moliya
- Yozuvlar ro'yxati: tur, oy, kategoriya, loyiha, valyuta bo'yicha filtr. Kunlar bo'yicha guruhlanadi.
- Qo'shish formasi: hamma 6 tur, UZS/USD, kurs avtomatik CBU'dan olinadi va ko'rsatiladi, kategoriya, loyiha, to'lov usuli. Saqlash Telegram **MainButton** orqali.
- Tablar: **Qarzlar** (mijozlar qarzi + qarz berildi/qaytdi), **Kutilayotgan to'lovlar**, **Jamg'arma**.
- Qarzdor mijoz kartasida "Eslatma xabari" tugmasi: tayyor matnni nusxalaydi yoki bot orqali yuboradi.
- Kategoriyalarni boshqarish. CSV/Excel eksport: fayl bot chatiga yuboriladi.

### 4.4 Kalendar
- Oy va hafta ko'rinishi: s'yomkalar, nashr sanalari (kontent kalendari), deadline'lar, vazifalar. Brend ranglari bilan belgilanadi.
- Kunni bosganda o'sha kun ro'yxati chiqadi. Vazifalar ro'yxati ustuvorlik, takrorlanish va loyiha bilan ko'rsatiladi. Bajarildi belgisi swipe yoki checkbox bilan qo'yiladi, haptic bilan.

### 4.5 Mijozlar va brendlar
- Mijoz kartasi: aloqa, barcha loyihalar, jami to'lagan summa, qarz.
- **Brend profili muharriri:** ohang, rang namunalari (hex), shriftlar, formatlar, "qilma" ro'yxati, `requires_fact_check` belgisi.

### 4.6 Xotira
- Kategoriyalar bo'yicha ko'rinish va **qidiruv** (mavjud gibrid qidiruv API orqali, manba va sana bilan).
- Tahrirlash, o'chirish, eski qaror tarixi (`superseded_by` zanjiri).
- **Tasdiq kutayotgan takliflar:** bot taklif qilgan yozuvlarni qabul qilish yoki rad etish.

### 4.7 O'qish
- **Flashcards:** SM-2 takrorlash, kartani ag'darish, "Bilardim / Qiyin / Bilmadim" tugmalari. Natija mavjud SM-2 maydonlarini yangilaydi.
- So'zlar ro'yxati, IELTS haftalik reja (bajarilganlar bilan), kitoblar progressi, odatlar (streak, haftalik grid), maqsadlar.

### 4.8 Texnika, Fayllar, Shablonlar
- Texnika: holat bo'yicha guruhlangan ro'yxat, ijara qaytarish sanasi, s'yomka oldi checklist ko'rinishi.
- Fayllar: disk bo'yicha guruhlanadi, zaxirasi yo'qlar ajratib ko'rsatiladi, o'chirish sanasi yaqinlashganlar belgilanadi.
- Shablonlar: ro'yxat, tahrir, o'zgaruvchilarni to'ldirib nusxalash.

### 4.9 Hisobotlar
- Davr tanlovchi (hafta / oy / yil / ixtiyoriy).
- Grafiklar: kirim va chiqim dinamikasi, harajat toifalari, mijozlar kesimida tushum, loyiha foydaliligi, topshirilgan videolar soni, vaqt qaysi ishga ketgani, maqsadlar progressi.
- Raqamlar botning hisobotlaridagi bilan **bir xil servis funksiyasidan** olinadi. Ilova va bot hech qachon har xil summa ko'rsatmasin, buni testla.

### 4.10 Sozlamalar
- Modullarni yoqish/o'chirish, ertalabki va kechki xabar vaqtlari, kunlik so'zlar vaqti va soni, til, ovozli javob (TTS), asosiy valyuta, vaqt zonasi.
- Backup va JSON eksport, Google Calendar ulash holati (agar 5-bosqich qilingan bo'lsa).

---

## 5. UX talablari

- **Mobil birinchi:** 360–430px kenglik asosiy. Telegram Desktop'da ham buzilmasin.
- Ranglar Telegram mavzusidan olinadi (`bg_color`, `text_color`, `hint_color`, `button_color`, `secondary_bg_color` va boshqalar). Light va dark rejim avtomatik. Brend ranglari faqat belgilarda ishlatiladi.
- Ichki sahifalarda Telegram **BackButton**, asosiy amallar uchun **MainButton** (Saqlash, Qo'shish). Muvaffaqiyat va xatoda **HapticFeedback**.
- `viewport` va safe area hisobga olinadi. `expand()` chaqiriladi, vertikal swipe bilan yopilib qolishning oldi olinadi (forma va kanbanda).
- Skeleton yuklanish, bo'sh holatlar ("Hali loyiha yo'q. Botga yozing yoki + bosing"), tushunarli o'zbekcha xatolar, internet uzilganda qayta urinish.
- Summalar `1 500 000 so'm` va `$1,250` formatida, sanalar `20-dekabr, shanba` ko'rinishida, foydalanuvchi vaqt zonasida.
- Interfeys o'zbek tilida (lotin), i18n tuzilmasi ru/en uchun tayyor bo'lsin.
- Tez ishlashi kerak: birinchi yuklanish ~200KB gzip atrofida, route bo'yicha code-splitting, grafiklar kerak bo'lganda yuklanadi.

---

## 6. API

- `app/api/` ichida modullar bo'yicha routerlar: `auth`, `today`, `projects`, `content_items`, `revisions`, `clients`, `brands`, `finance`, `tasks`, `calendar`, `memory`, `learning`, `equipment`, `storage`, `templates`, `reports`, `settings`, `export`.
- Pydantic sxemalar, xatolar uchun yagona format, ro'yxatlar uchun cursor pagination.
- Servislarda bo'lmagan logika avval `services/` ga qo'shiladi va testlanadi, keyin endpointda ishlatiladi.
- Moliya va o'chirish endpointlarida idempotency (`Idempotency-Key` header): MainButton ikki marta bosilsa ham ikki yozuv yaratilmasin.
- Bot va ilova bir vaqtda o'zgartirsa: `updated_at` orqali optimistic concurrency. Ziddiyat bo'lsa ilova "ma'lumot yangilandi" deb qayta yuklaydi.

---

## 7. Bosqichlar

1. **Poydevor:** FastAPI, initData auth, session, CORS, OpenAPI → TS klient generatsiyasi, Vite skeleti, Telegram SDK, tema, tab bar, Caddy + HTTPS deploy, botda menu tugmasi va `/app`.
   *Qabul:* ilova Telegram ichida ochiladi, foydalanuvchini taniydi, begona foydalanuvchi kira olmaydi, light/dark to'g'ri.
2. **Bugun + Loyihalar:** bosh sahifa, loyihalar ro'yxati, loyiha sahifasi, video kartalar kanbani, tuzatishlar, vaqt hisobi.
3. **Moliya + Hisobotlar:** yozuvlar, forma, qarzlar, kutilayotgan to'lovlar, eksport, grafiklar.
   *Qabul:* ilova va bot bir xil raqamlarni ko'rsatadi.
4. **Kalendar, Vazifalar, Mijozlar/Brendlar, Xotira.**
5. **O'qish, Texnika, Fayllar, Shablonlar, Sozlamalar.**
6. **Deep link'lar** bot xabarlarida, yakuniy pardoz, performance, README.

---

## 8. Testlar

- **API (pytest, haqiqiy Postgres):**
  - initData validatsiyasi: to'g'ri, buzilgan hash, eskirgan `auth_date`, ruxsatsiz foydalanuvchi
  - har bir resurs uchun IDOR testlari
  - idempotency
  - bot va API hisobotlari mosligi
- **Frontend:** vitest (format funksiyalari, sana/valyuta), **Playwright** e2e. Soxta `window.Telegram.WebApp` obyekti va test initData bilan 390px'da asosiy oqimlar: loyiha ochish, video statusini o'zgartirish, xarajat qo'shish, flashcard takrorlash. Light va dark skrinshotlar.
- Eski bot testlari o'tishda davom etadi.

## 9. README

Mini App'ni BotFather'da ulash (`/newapp` yoki menu button), domen va HTTPS, lokal ishlab chiqishda tunnel, test bot, `npm run gen:api`, deploy, yangi ekran qo'shish yo'riqnomasi.
