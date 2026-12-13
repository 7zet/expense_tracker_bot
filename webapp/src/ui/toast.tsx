import { useSyncExternalStore } from 'react'
import { haptic } from '../telegram'
import { errorText } from './base'

type Toast = { text: string; bad: boolean }
let current: Toast | null = null
let timer: ReturnType<typeof setTimeout>
const listeners = new Set<() => void>()

function show(next: Toast | null) {
  current = next
  listeners.forEach((listener) => listener())
}

function open(text: string, bad: boolean) {
  clearTimeout(timer)
  show({ text, bad })
  timer = setTimeout(() => show(null), bad ? 5000 : 2500)
}

export const toast = {
  ok(text: string) {
    haptic.success()
    open(text, false)
  },
  error(error: unknown) {
    haptic.error()
    open(errorText(error), true)
  },
  /** Xato emas, lekin e'tibor talab qiladi */
  warn(text: string) {
    haptic.success()
    open(text, true)
  },
}

export function Toaster() {
  const value = useSyncExternalStore((listener) => (listeners.add(listener), () => listeners.delete(listener)), () => current)
  return (
    <div aria-live="polite" className="pointer-events-none fixed inset-x-4 z-50 mx-auto max-w-md" style={{ top: 'calc(0.75rem + var(--safe-top))' }}>
      {value && <div className="rounded-xl bg-ink px-4 py-3 text-center text-sm text-bg shadow-lg">{value.bad ? '⚠️ ' : '✓ '}{value.text}</div>}
    </div>
  )
}
