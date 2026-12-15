/** Interfeys matnlari. Yangi til: shu shakldagi ru.ts yoki en.ts (Texts turi yetishmagan kalitni topadi). */
export const uz = {
  tabs: { today: 'Bugun', projects: 'Loyihalar', finance: 'Moliya', calendar: 'Kalendar', more: "Ko'proq" },
  common: {
    save: 'Saqlash', add: "Qo'shish", edit: 'Tahrirlash', remove: "O'chirish", cancel: 'Bekor qilish', copy: 'Nusxalash',
    copied: 'Nusxalandi', retry: 'Qayta urinish', search: 'Qidirish', all: 'Hammasi', none: 'Tanlanmagan', more: "Yana ko'rsatish",
    saved: 'Saqlandi', removed: "O'chirildi", project: 'Loyiha', date: 'Sana', notes: 'Izoh', amount: "Summa, so'm", name: 'Nomi',
    openBot: 'Botga yozish', sendToBot: 'Botga yuborish', sent: 'Bot chatiga yuborildi', close: 'Yopish', today: 'Bugun',
    call: "Qo'ng'iroq", previous: 'Oldingi', next: 'Keyingi', required: "To'ldirish kerak", positive: "0 dan katta bo'lsin",
  },
  errors: {
    network: "Internetga ulanib bo'lmadi. Aloqani tekshirib, qayta urining",
    unknown: 'Kutilmagan xato yuz berdi', outsideTitle: 'Ilova Telegram ichida ishlaydi',
    outside: 'Botni oching va pastdagi "Ilova" tugmasini bosing.', denied: 'Kirib bo\'lmadi', notFound: 'Topilmadi',
  },
  today: {
    shoots: "S'yomkalar", deadlines: "Deadline'lar", waiting: 'Mijoz javobini kutayotganlar', tasks: 'Vazifalar', reminders: 'Eslatmalar',
    returns: 'Texnika qaytarish', files: 'Fayllar', noBackup: "zaxira nusxasi yo'q", toDelete: "o'chirsa bo'ladi",
    empty: "Bugun rejada hech narsa yo'q", emptyHint: 'Botga yozing yoki + ni bosing', month: 'Shu oy',
    income: 'Kirim', expense: 'Chiqim', net: 'Sof foyda', debt: 'Umumiy qarz', quickAdd: "Nima qo'shamiz?", noTime: "vaqti yo'q",
  },
  projects: {
    title: 'Loyihalar', one: 'Loyiha', new: 'Yangi loyiha', editTitle: 'Loyihani tahrirlash', active: 'Faol', list: "Ro'yxat", board: 'Doska',
    empty: "Hali loyiha yo'q", emptyHint: 'Botga yozing yoki + ni bosing', nothing: 'Mos loyiha topilmadi', info: "Ma'lumot", money: 'Pul',
    files: 'Fayllar', history: 'Tarix', status: 'Holati', client: 'Mijoz', phone: 'Telefon', type: 'Turi', shoot: "S'yomka", time: 'Vaqti',
    location: 'Joyi', price: 'Narxi', deadline: 'Topshirish muddati', advance: 'Avans', method: "To'lov usuli", paid: "To'langan", spent: 'Harajat',
    profit: 'Sof foyda', debt: 'Qarz', noPrice: 'Narx kelishilmagan', delivered: 'Topshirilgan', payments: "To'lovlar", expenses: 'Harajatlar',
    titleHint: "Bo'sh qoldirsangiz, mijoz ismidan olinadi", conflict: "Shu kuni yana s'yomka bor", similar: "O'xshash mijozlar bor. Qaysi biri?",
    newClient: 'Yangi mijoz', move: "Ko'chirish", drag: "Kartani uzoq bosib, boshqa ustunga suring", change: "Holatini o'zgartirish",
  },
  finance: {
    title: 'Moliya', records: 'Yozuvlar', debts: 'Qarzlar', income: 'Kirim', expense: 'Chiqim', newIncome: "To'lov qo'shish",
    newExpense: "Harajat qo'shish", editIncome: "To'lov", editExpense: 'Harajat', category: 'Kategoriya', description: 'Nimaga', allMonths: 'Butun davr',
    empty: "Yozuv yo'q", noDebts: 'Hech kim qarz emas', total: 'Jami', message: 'Eslatma xabari', overpaid: "Narxdan ortiq to'landi:",
    sinceDelivery: 'topshirilganiga', days: 'kun', today: 'bugun topshirilgan', of: 'dan', noProject: 'Loyihasiz',
  },
  calendar: {
    title: 'Kalendar', month: 'Oy', week: 'Hafta', tasks: 'Vazifalar', shoot: "S'yomka", deadline: 'Deadline', task: 'Vazifa', empty: "Bu kunda hech narsa yo'q",
    noTasks: "Vazifa yo'q", showDone: 'Bajarilganlar ham', newTask: 'Yangi vazifa', editTask: 'Vazifa', newReminder: 'Yangi eslatma', due: 'Muddati', dueTime: 'Soati', dueTimeHint: 'Shu vaqtda eslatma keladi',
    remindAt: 'Qachon', taskTitle: 'Nima qilish kerak', reminderText: 'Nimani eslatay', late: "muddati o'tgan", done: 'Bajarildi',
    reminders: 'Eslatmalar', noReminders: "Eslatma yo'q", cancelReminder: 'Eslatma bekor qilinsinmi?', items: 'ta yozuv',
  },
  more: {
    title: "Ko'proq", clients: 'Mijozlar', equipment: 'Texnika', files: 'Fayllar', templates: 'Shablonlar', reports: 'Hisobotlar', settings: 'Sozlamalar',
  },
  clients: {
    one: 'Mijoz', new: 'Yangi mijoz', empty: "Hali mijoz yo'q", name: 'Ismi', phone: 'Telefon', paid: "Jami to'lagan", debt: 'Qarzi', projects: 'loyiha',
    exists: 'Bu mijoz allaqachon bor', similar: "O'xshash mijoz bor", addAnyway: "Baribir yangi qo'shish",
    total: 'Jami', newProject: 'Yangi loyiha',
  },
  equipment: {
    one: 'Texnika', new: 'Yangi texnika', empty: "Hali texnika yo'q", category: 'Turi', serial: 'Seriya raqami', price: 'Narxi', status: 'Holati',
    holder: 'Kimda / kimdan', returnDate: 'Qaytarish sanasi', checklist: "S'yomka oldi checklist", list: "Ro'yxat", tomorrow: "Ertangi s'yomka",
    noShoots: "Ertaga s'yomka yo'q", steps: 'Tayyorgarlik', take: 'Olib ketish',
  },
  files: {
    one: 'Fayl', new: 'Yangi fayl yozuvi', empty: "Hali fayl yozuvi yo'q", disk: 'Disk', path: 'Papka', size: 'Hajmi, GB', backup: 'Zaxira nusxasi bor',
    deleteAfter: "Qachondan keyin o'chirsa bo'ladi", noBackup: "Zaxirasi yo'q", hasBackup: 'Zaxira bor', deleteOn: "o'chirish",
  },
  templates: {
    one: 'Shablon', new: 'Yangi shablon', empty: "Hali shablon yo'q", body: 'Matn', hint: "O'zgaruvchilar: {mijoz}, {sana}, {summa}, {qarz}",
    fill: "To'ldirib nusxalash", missing: "To'ldirilmadi:", choose: 'Loyihani tanlang', noProject: 'Loyihasiz',
  },
  reports: {
    title: 'Hisobotlar', week: 'Hafta', month: 'Oy', year: 'Yil', custom: 'Davr', from: 'Dan', to: 'Gacha', flow: 'Kirim va chiqim',
    categories: 'Harajat toifalari', clients: "Eng ko'p to'laganlar", projects: 'Loyihalar foydasi', types: 'Loyiha turlari', delivered: 'Topshirilgan loyihalar',
    previous: 'oldingi davrga nisbatan', empty: "Bu davrda pul harakati yo'q", table: "Jadval ko'rinishi", chart: "Grafik ko'rinishi",
    export: 'Eksport', exportHint: 'Fayl bot chatiga yuboriladi', period: 'Davr',
  },
  settings: {
    title: 'Sozlamalar', name: 'Ismingiz', tz: 'Vaqt zonasi', brief: 'Ertalabki brif', briefTime: 'Brif vaqti', calls: "Eslatma uchun qo'ng'iroq", callsHint: "Telegram orqali. Ulash va sinash: botda /qongiroq",
    hint: "Brif har kuni shu vaqtda bot chatiga keladi", language: 'Bot javob tili', languageHint: 'Suhbatdagi javoblar tili. Ilova va tayyor xabarlar hozircha o\'zbekcha',
    languages: { uz: "O'zbekcha (lotin)", uz_cyrl: 'Ўзбекча (кирилл)', ru: 'Русский', en: 'English' },
    modules: "Bo'limlar", offTitle: "Bu bo'lim o'chirilgan", offHint: "Yozuvlar joyida turibdi. Sozlamalarda qayta yoqsangiz bo'ladi", open: 'Sozlamalarni ochish',
  },
}

export type Texts = typeof uz
