import { useInfiniteQuery, useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router'
import { api, type Schemas } from '../api/client'
import { t } from '../i18n'
import { addMonths, groupBy, longDate, money, monthEnd, monthName, monthStart } from '../lib/format'
import { upper } from '../lib/status'
import { AddButton, Button, Chips, Empty, Failed, Load, Loading, Row, Screen, Section, Sheet, Stat, Tabs } from '../ui/base'
import { copy } from '../ui/native'
import { Phone } from '../ui/parts'
import { toast } from '../ui/toast'
import { moneyState } from './Record'

const s = t.finance

export default function Finance() {
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') === 'debts' ? 'debts' : 'records'
  return (
    <Screen title={s.title}>
      <Tabs value={tab} onChange={(value) => setParams({ tab: value }, { replace: true })} items={[{ value: 'records', label: s.records }, { value: 'debts', label: s.debts }]} />
      {tab === 'debts' ? <Debts /> : <Records />}
    </Screen>
  )
}

type Kind = 'all' | Schemas['MoneyRow']['kind']

function Records() {
  const me = useQuery({ queryKey: ['me'], queryFn: api.me })
  return <Load query={me}>{(data) => <RecordList today={data.today} categories={data.options.expense_categories} />}</Load>
}

function RecordList({ today, categories }: { today: string; categories: Schemas['Options']['expense_categories'] }) {
  const navigate = useNavigate()
  const projects = useQuery({ queryKey: ['projects'], queryFn: api.projects })
  const [month, setMonth] = useState<string | null>(monthStart(today))
  const [kind, setKind] = useState<Kind>('all')
  const [category, setCategory] = useState('')
  const [project, setProject] = useState('')
  const [adding, setAdding] = useState(false)
  const filter = {
    from: month ?? undefined, to: month ? monthEnd(month) : undefined, kind: kind === 'all' ? undefined : kind,
    category: (category || undefined) as Schemas['MoneyRow']['category'] ?? undefined, project_id: project ? Number(project) : undefined,
  }
  const query = useInfiniteQuery({
    queryKey: ['money', filter], initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) => api.money({ ...filter, cursor: pageParam, limit: 50 }), getNextPageParam: (page) => page.next_cursor ?? undefined,
  })
  const pages = query.data?.pages
  const days = groupBy(pages?.flatMap((page) => page.items) ?? [], (row) => row.day)
  const select = 'min-h-11 min-w-0 flex-1 rounded-xl bg-card px-3'
  return (
    <>
      <div className="flex items-center justify-between rounded-2xl bg-card">
        <button type="button" aria-label={t.common.previous} disabled={!month} onClick={() => setMonth(addMonths(month!, -1))} className="size-12 text-xl">‹</button>
        <button type="button" onClick={() => setMonth(month ? null : monthStart(today))} className="min-h-12 flex-1 font-medium">{month ? upper(monthName(month)) : s.allMonths}</button>
        <button type="button" aria-label={t.common.next} disabled={!month || month >= monthStart(today)} onClick={() => setMonth(addMonths(month!, 1))} className="size-12 text-xl">›</button>
      </div>
      <Chips label={s.title} value={kind} onChange={(value) => { setKind(value); if (value === 'payment') setCategory('') }} items={[{ value: 'all', label: t.common.all }, { value: 'payment', label: s.income }, { value: 'expense', label: s.expense }]} />
      <div className="flex gap-2">
        <select aria-label={s.category} value={category} onChange={(event) => setCategory(event.target.value)} className={select} disabled={kind === 'payment'}>
          <option value="">{s.category}</option>
          {categories.map((value) => <option key={value}>{value}</option>)}
        </select>
        <select aria-label={t.common.project} value={project} onChange={(event) => setProject(event.target.value)} className={select}>
          <option value="">{t.common.project}</option>
          {projects.data?.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
        </select>
      </div>
      {!pages ? (query.error ? <Failed error={query.error} retry={() => void query.refetch()} /> : <Loading />) : (
        <>
          <div className="grid grid-cols-2 gap-2">
            <Stat label={s.income} value={pages[0].income} />
            <Stat label={s.expense} value={pages[0].expense} />
          </div>
          {!days.size && <Empty title={s.empty} />}
          {[...days].map(([day, rows]) => (
            <Section key={day} title={longDate(day)}>
              {rows.map((row) => (
                <Row
                  key={row.kind + row.id} to={`/finance/${row.kind}/${row.id}/edit`} state={moneyState(row)}
                  title={row.kind === 'payment' ? (row.client_name ?? s.income) : (row.note ?? upper(row.category!))}
                  note={[row.kind === 'payment' ? row.note : row.note && row.category, row.project_title, row.method].filter(Boolean).join(' · ')}
                  side={<span className={row.kind === 'payment' ? 'font-medium text-good' : 'font-medium'}>{row.kind === 'payment' ? '+' : '−'}{money(row.amount)}</span>}
                />
              ))}
            </Section>
          ))}
          {query.hasNextPage && <Button onClick={() => void query.fetchNextPage()} disabled={query.isFetchingNextPage}>{t.common.more}</Button>}
        </>
      )}
      <AddButton label={t.common.add} onClick={() => setAdding(true)} />
      {adding && (
        <Sheet title={t.today.quickAdd} onClose={() => setAdding(false)}>
          <Section>
            <Row title={s.expense} onClick={() => navigate('/finance/expense/new')} />
            <Row title={s.income} onClick={() => navigate('/finance/payment/new')} />
          </Section>
        </Sheet>
      )}
    </>
  )
}

function Debts() {
  const query = useQuery({ queryKey: ['debts'], queryFn: api.debts })
  const [message, setMessage] = useState<{ id: number; text: string } | null>(null)
  const load = useMutation({ mutationFn: (id: number) => api.debtMessage(id, false), onSuccess: ({ text }, id) => setMessage({ id, text }), onError: toast.error })
  const send = useMutation({
    mutationFn: (id: number) => api.debtMessage(id, true), onError: toast.error,
    onSuccess: () => { toast.ok(t.common.sent); setMessage(null) },
  })
  return (
    <Load query={query}>
      {(data) => !data.count ? <Empty title={s.noDebts} /> : (
        <>
          <Stat label={`${s.total} (${data.count})`} value={data.total} />
          {data.debts.map((d) => (
            <Section key={d.project_id}>
              <Row
                to={`/projects/${d.project_id}`} title={<span className="font-medium">{d.client_name}</span>}
                note={<>{d.title}<br />{d.days_since_delivery === null ? d.status : d.days_since_delivery === 0 ? s.today : `${s.sinceDelivery} ${d.days_since_delivery} ${s.days}`}</>}
                side={<><span className="font-semibold">{money(d.debt)}</span><br /><span className="text-sm text-hint">{money(d.price)}{s.of}</span></>}
              />
              <div className="flex items-center justify-between px-4">
                <button type="button" className="min-h-11 font-medium text-accent-ink" disabled={load.isPending} onClick={() => load.mutate(d.project_id)}>{s.message}</button>
                {d.client_phone && <Phone number={d.client_phone} />}
              </div>
            </Section>
          ))}
          {message && (
            <Sheet title={s.message} onClose={() => setMessage(null)}>
              <p className="mb-4 rounded-2xl bg-card p-4 whitespace-pre-wrap">{message.text}</p>
              <div className="flex gap-2">
                <Button className="flex-1" onClick={() => void copy(message.text)}>{t.common.copy}</Button>
                <Button className="flex-1" kind="main" disabled={send.isPending} onClick={() => send.mutate(message.id)}>{t.common.sendToBot}</Button>
              </div>
            </Sheet>
          )}
        </>
      )}
    </Load>
  )
}
