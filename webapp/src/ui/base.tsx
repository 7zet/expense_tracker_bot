import { type ReactNode, useEffect, useRef } from 'react'
import { Link } from 'react-router'
import { ApiError } from '../api/client'
import { t } from '../i18n'
import { money } from '../lib/format'

const join = (...names: (string | false | undefined)[]) => names.filter(Boolean).join(' ')

export function Screen({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <main className="mx-auto flex max-w-2xl flex-col gap-4 px-4 pt-4">
      <header className="flex min-h-9 items-center justify-between gap-3">
        <h1 className="min-w-0 text-2xl font-bold break-words">{title}</h1>
        {action}
      </header>
      {children}
    </main>
  )
}

export function Section({ title, action, children }: { title?: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section>
      {title && (
        <div className="mb-1.5 flex items-center justify-between gap-2 px-1">
          <h2 className="text-sm font-medium text-hint">{title}</h2>
          {action}
        </div>
      )}
      <div className="divide-y divide-line overflow-hidden rounded-2xl bg-card">{children}</div>
    </section>
  )
}

type RowProps = {
  title: ReactNode
  note?: ReactNode
  side?: ReactNode
  before?: ReactNode
  to?: string
  state?: unknown
  onClick?: () => void
}

export function Row({ title, note, side, before, to, state, onClick }: RowProps) {
  const body = (
    <>
      {before}
      <span className="min-w-0 flex-1">
        <span className="block break-words">{title}</span>
        {note && <span className="block text-sm break-words text-hint">{note}</span>}
      </span>
      {side && <span className="shrink-0 text-right">{side}</span>}
    </>
  )
  const look = 'flex min-h-12 w-full items-center gap-3 px-4 py-2.5 text-left'
  if (to) return <Link to={to} state={state} className={look}>{body}</Link>
  if (onClick) return <button type="button" onClick={onClick} className={look}>{body}</button>
  return <div className={look}>{body}</div>
}

const TONES = {
  plain: 'bg-ink/8 text-ink',
  good: 'bg-good/15 text-good',
  warn: 'bg-warn/15 text-warn',
  bad: 'bg-danger/12 text-danger',
}
export type Tone = keyof typeof TONES

export const Badge = ({ tone = 'plain', children }: { tone?: Tone; children: ReactNode }) => (
  <span className={join('inline-block rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap', TONES[tone])}>{children}</span>
)

export function Button({ children, onClick, kind = 'soft', disabled, className }: {
  children: ReactNode; onClick: () => void; kind?: 'main' | 'soft' | 'danger'; disabled?: boolean; className?: string
}) {
  const look = {
    main: 'bg-accent text-on-accent', soft: 'bg-accent/12 text-accent-ink', danger: 'bg-danger/12 text-danger',
  }[kind]
  return (
    <button type="button" onClick={onClick} disabled={disabled} className={join('min-h-11 rounded-xl px-4 font-medium', look, className)}>
      {children}
    </button>
  )
}

export function Chips<T extends string>({ items, value, onChange, label }: {
  items: { value: T; label: string }[]; value: T; onChange: (value: T) => void; label: string
}) {
  return (
    <div role="group" aria-label={label} className="no-scrollbar -mx-4 flex gap-2 overflow-x-auto px-4">
      {items.map((item) => (
        <button
          key={item.value} type="button" aria-pressed={item.value === value} onClick={() => onChange(item.value)}
          className={join('min-h-9 shrink-0 rounded-full px-3.5 text-sm font-medium', item.value === value ? 'bg-accent text-on-accent' : 'bg-card text-ink')}
        >
          {item.label}
        </button>
      ))}
    </div>
  )
}

export function Tabs<T extends string>({ items, value, onChange }: {
  items: { value: T; label: string }[]; value: T; onChange: (value: T) => void
}) {
  return (
    <div role="tablist" className="flex rounded-xl bg-ink/8 p-1">
      {items.map((item) => (
        <button
          key={item.value} type="button" role="tab" aria-selected={item.value === value} onClick={() => onChange(item.value)}
          className={join('min-h-9 flex-1 rounded-lg px-1 text-sm font-medium', item.value === value ? 'bg-card text-ink' : 'text-hint')}
        >
          {item.label}
        </button>
      ))}
    </div>
  )
}

export const Stat = ({ label, value, tone, note }: { label: string; value: number; tone?: 'good' | 'bad'; note?: string }) => (
  <div className="min-w-0 rounded-2xl bg-card px-4 py-3">
    <div className="text-sm text-hint">{label}</div>
    <div className={join('text-lg font-semibold break-words', tone === 'good' && 'text-good', tone === 'bad' && 'text-danger')}>{money(value)}</div>
    {note && <div className="text-xs text-hint">{note}</div>}
  </div>
)

export const Empty = ({ title, hint }: { title: string; hint?: string }) => (
  <div className="rounded-2xl bg-card px-6 py-10 text-center">
    <div className="font-medium">{title}</div>
    {hint && <div className="mt-1 text-sm text-hint">{hint}</div>}
  </div>
)

export const Loading = () => (
  <div role="status" aria-label="Yuklanmoqda" className="flex flex-col gap-3">
    {[24, 16, 16].map((height, i) => (
      <div key={i} className="animate-pulse rounded-2xl bg-card" style={{ height: `${height / 4}rem` }} />
    ))}
  </div>
)

export const errorText = (error: unknown): string => (error instanceof ApiError ? error.message : t.errors.unknown)

export const Failed = ({ error, retry }: { error: unknown; retry: () => void }) => (
  <div role="alert" className="rounded-2xl bg-card px-6 py-8 text-center">
    <p className="mb-4">{errorText(error)}</p>
    <Button onClick={retry}>{t.common.retry}</Button>
  </div>
)

/** So'rov holatini bir xil ko'rsatadi: yuklanmoqda, xato yoki ma'lumot. */
export function Load<T>({ query, children }: {
  query: { data: T | undefined; error: unknown; refetch: () => unknown }; children: (data: T) => ReactNode
}) {
  if (query.data !== undefined) return <>{children(query.data)}</>
  if (query.error) return <Failed error={query.error} retry={() => void query.refetch()} />
  return <Loading />
}

export function Sheet({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    ref.current?.showModal()
  }, [])
  return (
    <dialog
      ref={ref} aria-label={title} onClose={onClose}
      onClick={(event) => event.target === ref.current && ref.current?.close()}
      className="mx-auto mt-auto mb-0 max-h-[80vh] w-full max-w-2xl overflow-y-auto rounded-t-3xl bg-bg p-4 text-ink backdrop:bg-[#0008]"
      style={{ paddingBottom: 'calc(1rem + var(--safe-bottom))' }}
    >
      <div className="mb-3 flex items-center justify-between gap-3">
        <h2 className="text-lg font-semibold">{title}</h2>
        <button type="button" aria-label={t.common.close} onClick={() => ref.current?.close()} className="size-11 text-2xl text-hint">×</button>
      </div>
      {children}
    </dialog>
  )
}

export const Search = ({ value, onChange }: { value: string; onChange: (value: string) => void }) => (
  <input
    type="search" value={value} onChange={(event) => onChange(event.target.value)} placeholder={t.common.search} aria-label={t.common.search}
    className="min-h-11 w-full rounded-xl bg-card px-4 placeholder:text-hint"
  />
)

export const Check = ({ checked, label, onChange }: { checked: boolean; label: string; onChange: (checked: boolean) => void }) => (
  <span className="-m-2.5 flex p-2.5">
    <input type="checkbox" checked={checked} aria-label={label} onChange={(event) => onChange(event.target.checked)} className="size-6 accent-accent" />
  </span>
)

export const AddButton = ({ to, onClick, label }: { to?: string; onClick?: () => void; label: string }) => {
  const look = 'fixed right-4 z-10 flex size-14 items-center justify-center rounded-full bg-accent text-3xl text-on-accent shadow-lg'
  const style = { bottom: 'calc(5rem + var(--safe-bottom))' }
  return to
    ? <Link to={to} aria-label={label} className={look} style={style}>+</Link>
    : <button type="button" aria-label={label} onClick={onClick} className={look} style={style}>+</button>
}
