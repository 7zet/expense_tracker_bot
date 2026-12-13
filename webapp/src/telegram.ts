/** Telegram.WebApp ustidan yupqa qatlam. Eski Telegram versiyalarida yo'q imkoniyatlar jim o'tkazib yuboriladi. */

type Button = {
  setText(text: string): void
  show(): void
  hide(): void
  enable(): void
  disable(): void
  showProgress(leaveActive?: boolean): void
  hideProgress(): void
  onClick(handler: () => void): void
  offClick(handler: () => void): void
}

export type WebApp = {
  initData: string
  initDataUnsafe: { start_param?: string }
  colorScheme: 'light' | 'dark'
  isVersionAtLeast(version: string): boolean
  ready(): void
  expand(): void
  close(): void
  disableVerticalSwipes(): void
  onEvent(name: string, handler: () => void): void
  showConfirm(text: string, done: (ok: boolean) => void): void
  MainButton: Button
  BackButton: Pick<Button, 'show' | 'hide' | 'onClick' | 'offClick'>
  HapticFeedback: {
    notificationOccurred(kind: 'success' | 'error' | 'warning'): void
    selectionChanged(): void
  }
}

declare global {
  interface Window {
    Telegram?: { WebApp: WebApp }
  }
}

export const tg = window.Telegram?.WebApp
const since = (version: string) => Boolean(tg?.isVersionAtLeast(version))

export const insideTelegram = Boolean(tg?.initData)

export function startTelegram(): void {
  const paint = () => {
    document.documentElement.dataset.theme = tg?.colorScheme ?? 'light'
  }
  paint()
  if (!tg) return
  tg.onEvent('themeChanged', paint)
  tg.expand()
  // Ro'yxat yoki doskani pastga surganda ilova yopilib ketmasin
  if (since('7.7')) tg.disableVerticalSwipes()
  tg.ready()
}

export const haptic = {
  success: () => since('6.1') && tg!.HapticFeedback.notificationOccurred('success'),
  error: () => since('6.1') && tg!.HapticFeedback.notificationOccurred('error'),
  select: () => since('6.1') && tg!.HapticFeedback.selectionChanged(),
}

export function confirm(text: string): Promise<boolean> {
  if (!since('6.2')) return Promise.resolve(window.confirm(text))
  // Telegram oynasi 256 belgidan uzun matnni qabul qilmaydi
  const short = text.length > 250 ? `${text.slice(0, 249)}…` : text
  return new Promise((resolve) => tg!.showConfirm(short, resolve))
}

const START: Record<string, string> = {
  today: '/',
  debts: '/finance?tab=debts',
  reports: '/reports',
  calendar: '/calendar',
  tasks: '/calendar?tab=tasks',
}

/** t.me/bot/app?startapp=project_12 havolasidagi qiymat -> ilova ichidagi manzil */
export function startPath(param: string | undefined): string | null {
  if (!param) return null
  const project = /^project_(\d{1,18})$/.exec(param)
  return project ? `/projects/${project[1]}` : (START[param] ?? null)
}
