const MONTHS = [
  'yanvar', 'fevral', 'mart', 'aprel', 'may', 'iyun',
  'iyul', 'avgust', 'sentabr', 'oktabr', 'noyabr', 'dekabr',
]
const WEEKDAYS = ['yakshanba', 'dushanba', 'seshanba', 'chorshanba', 'payshanba', 'juma', 'shanba']
export const WEEK_SHORT = ['Du', 'Se', 'Cho', 'Pa', 'Ju', 'Sha', 'Ya']
const NBSP = ' '

/** 1500000 -> "1 500 000" */
export function digits(value: number): string {
  const text = String(Math.abs(value)).replace(/\B(?=(\d{3})+$)/g, NBSP)
  return value < 0 ? `−${text}` : text
}

export const money = (value: number): string => `${digits(value)}${NBSP}so'm`

/** Tor joylar uchun: 4,5 mln, 180 ming (botdagi grafik bilan bir xil qoida) */
export function compactMoney(value: number): string {
  for (const [size, name] of [[1e9, 'mlrd'], [1e6, 'mln'], [1e3, 'ming']] as const) {
    if (Math.abs(value) >= size - size / 2000) {
      const text = (Math.abs(value) / size).toFixed(1).replace('.0', '').replace('.', ',')
      return `${value < 0 ? '−' : ''}${text}${NBSP}${name}`
    }
  }
  return digits(value)
}

/** Foydalanuvchi yozgan "1 500 000" -> 1500000; raqam bo'lmasa null */
export function parseMoney(text: string): number | null {
  const only = text.replace(/\D/g, '')
  return only ? Number(only) : null
}

// Sanalar 'YYYY-MM-DD' matn. UTC'da hisoblanadi: telefon zonasi kunni surib yubormaydi.
const at = (day: string) => new Date(`${day}T00:00:00Z`)
const iso = (date: Date) => date.toISOString().slice(0, 10)

export function addDays(day: string, count: number): string {
  const date = at(day)
  date.setUTCDate(date.getUTCDate() + count)
  return iso(date)
}

export const daysBetween = (from: string, to: string): number =>
  Math.round((at(to).getTime() - at(from).getTime()) / 86_400_000)

/** "20-dekabr", yil boshqa bo'lsa "20-dekabr 2025" */
export function shortDate(day: string, today?: string): string {
  const date = at(day)
  const year = today && today.slice(0, 4) !== day.slice(0, 4) ? ` ${date.getUTCFullYear()}` : ''
  return `${date.getUTCDate()}-${MONTHS[date.getUTCMonth()]}${year}`
}

/** "20-dekabr, shanba" */
export const longDate = (day: string): string => `${shortDate(day)}, ${WEEKDAYS[at(day).getUTCDay()]}`

/** "dekabr 2026" */
export const monthName = (day: string): string => `${MONTHS[Number(day.slice(5, 7)) - 1]} ${day.slice(0, 4)}`

export const monthStart = (day: string): string => `${day.slice(0, 7)}-01`

export function monthEnd(day: string): string {
  const date = at(monthStart(day))
  date.setUTCMonth(date.getUTCMonth() + 1)
  return addDays(iso(date), -1)
}

export function addMonths(day: string, count: number): string {
  const date = at(monthStart(day))
  date.setUTCMonth(date.getUTCMonth() + count)
  return iso(date)
}

/** Hafta dushanbadan boshlanadi */
export const weekStart = (day: string): string => addDays(day, -((at(day).getUTCDay() + 6) % 7))

/** Oy to'ri: to'liq haftalar, dushanbadan yakshanbagacha */
export function monthGrid(day: string): string[] {
  const first = weekStart(monthStart(day))
  const last = addDays(weekStart(monthEnd(day)), 6)
  return Array.from({ length: daysBetween(first, last) + 1 }, (_, i) => addDays(first, i))
}

/** "bugun", "ertaga", "3 kun qoldi", "2 kun o'tib ketdi" */
export function dueText(days: number): string {
  if (days < 0) return `${-days} kun o'tib ketdi`
  return days === 0 ? 'bugun' : days === 1 ? 'ertaga' : `${days} kun qoldi`
}

export function percentChange(now: number, before: number): number | null {
  return before ? Math.round(((now - before) * 100) / Math.abs(before)) : null
}

/** Map.groupBy o'rnida: eski telefonlardagi Telegram brauzeri uni bilmaydi */
export function groupBy<T, K>(rows: T[], keyOf: (row: T) => K): Map<K, T[]> {
  const groups = new Map<K, T[]>()
  for (const row of rows) {
    const key = keyOf(row)
    const group = groups.get(key)
    if (group) group.push(row)
    else groups.set(key, [row])
  }
  return groups
}
