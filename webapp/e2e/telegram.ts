/** Telegram ichidagi muhitning soxtasi: imzolangan initData, mavzu ranglari va tugmalar. */
import { createHmac } from 'node:crypto'
import { test as base, expect, type Page } from '@playwright/test'

const TOKEN = '123456:E2E' // tests/e2e_server.py dagi bilan bir xil

export function initData(userId: number, token = TOKEN): string {
  const data: Record<string, string> = {
    auth_date: String(Math.floor(Date.now() / 1000)), query_id: 'AA', user: JSON.stringify({ id: userId, first_name: 'Videograf', is_bot: false }),
  }
  const check = Object.keys(data).sort().map((key) => `${key}=${data[key]}`).join('\n')
  const secret = createHmac('sha256', 'WebAppData').update(token).digest()
  return new URLSearchParams({ ...data, hash: createHmac('sha256', secret).update(check).digest('hex') }).toString()
}

const THEMES = {
  light: { 'bg-color': '#ffffff', 'secondary-bg-color': '#efeff4', 'section-bg-color': '#ffffff', 'text-color': '#000000', 'subtitle-text-color': '#6d6d72', 'button-color': '#0070e0', 'button-text-color': '#ffffff', 'accent-text-color': '#0069d2', 'destructive-text-color': '#d92d20' },
  dark: { 'bg-color': '#17212b', 'secondary-bg-color': '#0e1621', 'section-bg-color': '#17212b', 'text-color': '#f5f5f5', 'subtitle-text-color': '#8a9bab', 'button-color': '#2f6ea5', 'button-text-color': '#ffffff', 'accent-text-color': '#6ab3f3', 'destructive-text-color': '#ec6a6a' },
}

type Options = { user?: number; dark?: boolean; start?: string; data?: string }

export async function openIn(page: Page, path: string, { user = 1, dark = false, start, data = initData(user) }: Options = {}) {
  await page.route('https://telegram.org/**', (route) => route.fulfill({ contentType: 'text/javascript', body: '' }))
  await page.addInitScript(({ data, start, theme, scheme }) => {
    const button = () => {
      const handlers = new Set<() => void>()
      const state = {
        text: '', visible: false, enabled: true, press: () => state.visible && state.enabled && handlers.forEach((handler) => handler()),
        setText: (text: string) => { state.text = text }, show: () => { state.visible = true }, hide: () => { state.visible = false },
        enable: () => { state.enabled = true }, disable: () => { state.enabled = false }, showProgress() {}, hideProgress() {},
        onClick: (handler: () => void) => handlers.add(handler), offClick: (handler: () => void) => handlers.delete(handler),
      }
      return state
    }
    const webApp = {
      initData: data, initDataUnsafe: { start_param: start }, colorScheme: scheme, isVersionAtLeast: () => true,
      ready() {}, expand() {}, close() {}, disableVerticalSwipes() {}, onEvent() {},
      showConfirm: (text: string, done: (ok: boolean) => void) => { (window as any).asked = text; done(true) },
      MainButton: button(), BackButton: button(), HapticFeedback: { notificationOccurred() {}, selectionChanged() {} },
    }
    ;(window as any).Telegram = { WebApp: webApp }
    const paint = () => Object.entries(theme).forEach(([name, value]) => document.documentElement.style.setProperty(`--tg-theme-${name}`, value))
    if (document.documentElement) paint()
    document.addEventListener('DOMContentLoaded', paint)
  }, { data, start, theme: THEMES[dark ? 'dark' : 'light'], scheme: dark ? 'dark' : 'light' })
  await page.goto(path)
}

export const press = (page: Page, name: 'MainButton' | 'BackButton') => page.evaluate((key) => (window as any).Telegram.WebApp[key].press(), name)
export const buttonState = (page: Page, name: 'MainButton' | 'BackButton') =>
  page.evaluate((key) => { const { text, visible } = (window as any).Telegram.WebApp[key]; return { text, visible } }, name)

/** Har testda: konsolda xato bo'lmasin va sahifa yon tomonga chiqib ketmasin */
export const test = base.extend<{ clean: void }>({
  clean: [async ({ page }, use, info) => {
    const problems: string[] = []
    page.on('pageerror', (error) => problems.push(String(error)))
    page.on('console', (message) => message.type() === 'error' && problems.push(message.text()))
    await use()
    if (!info.tags.includes('@errors')) expect(problems).toEqual([])
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
  }, { auto: true }],
})
export { expect }
