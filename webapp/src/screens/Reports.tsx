import { useMutation, useQuery } from '@tanstack/react-query'
import { lazy, Suspense, useState } from 'react'
import { useSearchParams } from 'react-router'
import { api, type Schemas } from '../api/client'
import { t } from '../i18n'
import { addDays, addMonths, digits, money, monthEnd, monthName, monthStart, percentChange, shortDate, weekStart } from '../lib/format'
import { upper } from '../lib/status'
import { Button, Empty, Load, Loading, Row, Screen, Section, Stat, Tabs } from '../ui/base'
import { toast } from '../ui/toast'

const FlowChart = lazy(() => import('./FlowChart'))
const s = t.reports
type Period = 'week' | 'month' | 'year' | 'custom'

/** Tugamagan davr bugungacha olinadi: oldingi davr bilan teng uzunlikda solishtiriladi. */
export function periodOf(kind: 'week' | 'month' | 'year', day: string, today: string): [string, string] {
  const [from, to] = kind === 'week' ? [weekStart(day), addDays(weekStart(day), 6)]
    : kind === 'month' ? [monthStart(day), monthEnd(day)] : [`${day.slice(0, 4)}-01-01`, `${day.slice(0, 4)}-12-31`]
  return [from, to > today ? today : to]
}

export default function Reports() {
  const me = useQuery({ queryKey: ['me'], queryFn: api.me })
  return <Screen title={s.title}><Load query={me}>{({ today }) => <Body today={today} />}</Load></Screen>
}

function Body({ today }: { today: string }) {
  // Bot xabaridagi tugma o'sha xabar haqidagi davrni ochadi: /reports?period=week&day=2026-12-07
  const [params] = useSearchParams()
  const linked = params.get('day') ?? ''
  const [period, setPeriod] = useState<Period>(params.get('period') === 'week' ? 'week' : 'month')
  const [day, setDay] = useState(/^\d{4}-\d\d-\d\d$/.test(linked) && linked < today ? linked : today)
  const [custom, setCustom] = useState<[string, string]>([monthStart(today), today])
  const [from, to] = period === 'custom' ? custom : periodOf(period, day, today)
  const valid = Boolean(from && to && from <= to)
  const query = useQuery({ queryKey: ['report', from, to], queryFn: () => api.report(from, to), enabled: valid, placeholderData: (old) => old })
  const send = useMutation({ mutationFn: api.export, onSuccess: () => toast.ok(t.common.sent), onError: toast.error })
  const move = (step: number) => {
    const next = period === 'week' ? addDays(weekStart(day), step * 7) : addMonths(day, period === 'year' ? step * 12 : step)
    setDay(next > today ? today : next)
  }
  const title = period === 'month' ? upper(monthName(from)) : period === 'year' ? from.slice(0, 4) : `${shortDate(from)} – ${shortDate(to, today)}`
  const date = (index: 0 | 1, label: string) => (
    <label className="min-w-0 flex-1 text-sm text-hint">
      {label}
      <input
        type="date" max={today} value={custom[index]} className="mt-1 block min-h-12 w-full min-w-0 rounded-xl bg-card px-3 text-ink"
        onChange={(event) => setCustom(index ? [custom[0], event.target.value] : [event.target.value, custom[1]])}
      />
    </label>
  )
  return (
    <>
      <Tabs
        value={period} onChange={(value) => { setPeriod(value); setDay(today) }}
        items={[{ value: 'week', label: s.week }, { value: 'month', label: s.month }, { value: 'year', label: s.year }, { value: 'custom', label: s.custom }]}
      />
      {period === 'custom' ? <div className="flex gap-2">{date(0, s.from)}{date(1, s.to)}</div> : (
        <div className="flex items-center justify-between rounded-2xl bg-card">
          <button type="button" aria-label={t.common.previous} onClick={() => move(-1)} className="size-12 text-xl">‹</button>
          <span className="font-medium">{title}</span>
          <button type="button" aria-label={t.common.next} disabled={to >= today} onClick={() => move(1)} className="size-12 text-xl">›</button>
        </div>
      )}
      {valid && <Load query={query}>{(report) => <Numbers report={report} today={today} />}</Load>}
      <Section title={s.export}>
        <div className="p-4">
          <div className="flex gap-2">
            {(['xlsx', 'csv', 'json'] as const).map((format) => (
              <Button key={format} className="flex-1" disabled={send.isPending} onClick={() => send.mutate(format)}>{format === 'xlsx' ? 'Excel' : format.toUpperCase()}</Button>
            ))}
          </div>
          <p className="mt-2 text-sm text-hint">{s.exportHint}</p>
        </div>
      </Section>
    </>
  )
}

function Numbers({ report, today }: { report: Schemas['Report']; today: string }) {
  const { current, previous } = report
  const [table, setTable] = useState(false)
  const change = (key: 'income' | 'expense' | 'net') => {
    const percent = percentChange(current[key], previous[key])
    return percent === null ? undefined : `${percent > 0 ? '+' : percent < 0 ? '−' : ''}${digits(Math.abs(percent))}% ${s.previous}`
  }
  const label = (period: string) => (report.by === 'month' ? monthName(`${period.slice(0, 7)}-01`) : shortDate(period, today))
  const empty = !current.income && !current.expense
  return (
    <>
      <div className="grid grid-cols-2 gap-2">
        <Stat label={t.finance.income} value={current.income} note={change('income')} />
        <Stat label={t.finance.expense} value={current.expense} note={change('expense')} />
        <Stat label={t.today.net} value={current.net} note={change('net')} tone={current.net < 0 ? 'bad' : 'good'} />
        <div className="rounded-2xl bg-card px-4 py-3"><div className="text-sm text-hint">{s.delivered}</div><div className="text-lg font-semibold">{report.delivered}</div></div>
      </div>
      {empty ? <Empty title={s.empty} /> : (
        <>
          <Section title={s.flow} action={<button type="button" className="min-h-11 text-sm font-medium text-accent-ink" onClick={() => setTable(!table)}>{table ? s.chart : s.table}</button>}>
            {table ? (
              <table className="w-full text-sm">
                <thead><tr className="text-hint"><th className="px-4 py-2 text-left font-medium">{s.period}</th><th className="py-2 text-right font-medium">{t.finance.income}</th><th className="px-4 py-2 text-right font-medium">{t.finance.expense}</th></tr></thead>
                <tbody>
                  {report.flow.filter((row) => row.income || row.expense).map((row) => (
                    <tr key={row.period} className="border-t border-line"><td className="px-4 py-2">{label(row.period)}</td><td className="text-right tabular-nums">{digits(row.income)}</td><td className="px-4 text-right tabular-nums">{digits(row.expense)}</td></tr>
                  ))}
                </tbody>
              </table>
            ) : <Suspense fallback={<Loading />}><FlowChart flow={report.flow} by={report.by} label={label} /></Suspense>}
          </Section>
          {current.expenses_by_category.length > 0 && (
            <Section title={s.categories}>
              <div className="flex flex-col gap-3 p-4">
                {current.expenses_by_category.map((row) => (
                  <div key={row.category}>
                    <div className="flex justify-between gap-3 text-sm"><span>{upper(row.category)}</span><span>{money(row.amount)}</span></div>
                    <div className="mt-1 h-2 rounded-r bg-expense" style={{ width: `${Math.max(1, (row.amount * 100) / Math.max(...current.expenses_by_category.map((x) => x.amount)))}%` }} />
                  </div>
                ))}
              </div>
            </Section>
          )}
          {report.by_project.length > 0 && (
            <Section title={s.projects}>
              {report.by_project.map((row) => (
                <Row key={row.project_id} to={`/projects/${row.project_id}`} title={row.title} note={`+${digits(row.income)} / −${digits(row.expense)}`} side={<span className={row.profit < 0 ? 'text-danger' : ''}>{money(row.profit)}</span>} />
              ))}
            </Section>
          )}
          {current.by_project_type.length > 0 && (
            <Section title={s.types}>
              {current.by_project_type.map((row) => <Row key={row.type} title={upper(row.type)} note={`${row.projects} ${t.clients.projects}`} side={money(row.profit)} />)}
            </Section>
          )}
          {current.top_clients.length > 0 && (
            <Section title={s.clients}>
              {current.top_clients.map((row) => <Row key={row.client_id} to={`/clients/${row.client_id}`} title={row.name} side={money(row.amount)} />)}
            </Section>
          )}
        </>
      )}
    </>
  )
}
