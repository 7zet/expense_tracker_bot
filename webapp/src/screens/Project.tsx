import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { api } from '../api/client'
import { t } from '../i18n'
import { longDate, money, shortDate } from '../lib/format'
import { statusTone, upper } from '../lib/status'
import { Badge, Empty, Load, Row, Screen, Section, Stat, Tabs } from '../ui/base'
import { useModules } from '../ui/native'
import { Phone, StatusSheet } from '../ui/parts'

const s = t.projects
const addLink = 'flex min-h-11 items-center px-2 text-sm font-medium text-accent-ink'

export default function Project() {
  const id = Number(useParams().id)
  const query = useQuery({ queryKey: ['project', id], queryFn: () => api.project(id) })
  const me = useQuery({ queryKey: ['me'], queryFn: api.me })
  const has = useModules()
  const [tab, setTab] = useState<'info' | 'money' | 'files' | 'history'>('info')
  const [changing, setChanging] = useState(false)
  return (
    <Load query={query}>
      {(p) => {
        const today = me.data?.today
        return (
          <Screen title={p.title} action={<Link to={`/projects/${id}/edit`} className="flex min-h-11 items-center font-medium text-accent-ink">{t.common.edit}</Link>}>
            <Section>
              <Row title={s.status} onClick={() => setChanging(true)} side={<><Badge tone={statusTone(p.status)}>{p.status}</Badge> <span className="text-hint">›</span></>} />
            </Section>
            <Tabs
              value={tab} onChange={setTab}
              items={([{ value: 'info', label: s.info }, { value: 'money', label: s.money }, { value: 'files', label: s.files }, { value: 'history', label: s.history }] as const).filter(({ value }) => (value !== 'money' || has('finance')) && (value !== 'files' || has('files')))}
            />
            {tab === 'info' && (
              <Section>
                <div className="flex items-center pr-4">
                  <div className="min-w-0 flex-1"><Row to={`/clients/${p.client_id}`} title={p.client_name} note={p.client_phone ?? s.client} /></div>
                  {p.client_phone && <Phone number={p.client_phone} />}
                </div>
                <Row title={s.type} side={p.type} />
                {p.shoot_date && <Row title={s.shoot} side={`${longDate(p.shoot_date)}${p.shoot_time ? `, ${p.shoot_time}` : ''}`} />}
                {p.location && <Row title={p.location} note={s.location} />}
                {p.deadline && <Row title={s.deadline} side={longDate(p.deadline)} />}
                {p.delivered_on && <Row title={s.delivered} side={shortDate(p.delivered_on, today)} />}
                {p.notes && <Row title={<span className="whitespace-pre-wrap">{p.notes}</span>} note={t.common.notes} />}
              </Section>
            )}
            {tab === 'money' && (
              <>
                <div className="grid grid-cols-2 gap-2">
                  {p.price === null ? <div className="rounded-2xl bg-card px-4 py-3 text-sm text-hint">{s.noPrice}</div> : <Stat label={s.price} value={p.price} />}
                  <Stat label={s.paid} value={p.paid} />
                  <Stat label={s.spent} value={p.spent} />
                  <Stat label={s.profit} value={p.profit} tone={p.profit < 0 ? 'bad' : 'good'} />
                  {p.debt > 0 && <Stat label={s.debt} value={p.debt} tone="bad" />}
                </div>
                <Section title={s.payments} action={<Link className={addLink} to={`/finance/payment/new?project=${id}`}>+ {t.common.add}</Link>}>
                  {p.payments.length ? p.payments.map((x) => (
                    <Row key={x.id} to={`/finance/payment/${x.id}/edit`} state={x} title={money(x.amount)} note={[x.method, x.notes].filter(Boolean).join(', ')} side={shortDate(x.paid_on, today)} />
                  )) : <Row title={<span className="text-hint">{t.finance.empty}</span>} />}
                </Section>
                <Section title={s.expenses} action={<Link className={addLink} to={`/finance/expense/new?project=${id}`}>+ {t.common.add}</Link>}>
                  {p.expenses.length ? p.expenses.map((x) => (
                    <Row key={x.id} to={`/finance/expense/${x.id}/edit`} state={x} title={money(x.amount)} note={[x.category, x.description].filter(Boolean).join(', ')} side={shortDate(x.spent_on, today)} />
                  )) : <Row title={<span className="text-hint">{t.finance.empty}</span>} />}
                </Section>
              </>
            )}
            {tab === 'files' && (
              <Section title={s.files} action={<Link className={addLink} to={`/files/new?project=${id}`}>+ {t.common.add}</Link>}>
                {p.files.length ? p.files.map((f) => (
                  <Row
                    key={f.id} to={`/files/${f.id}/edit`} state={f} title={f.disk}
                    note={[f.path, f.size_gb && `${f.size_gb} GB`, f.delete_after && `${t.files.deleteOn}: ${shortDate(f.delete_after, today)}`].filter(Boolean).join(' · ')}
                    side={<Badge tone={f.has_backup ? 'good' : 'warn'}>{f.has_backup ? t.files.hasBackup : t.files.noBackup}</Badge>}
                  />
                )) : <Empty title={t.files.empty} />}
              </Section>
            )}
            {tab === 'history' && (
              <Section>{[...p.history].reverse().map((h) => <Row key={h.id} title={upper(h.to_status)} side={shortDate(h.changed_on, today)} />)}</Section>
            )}
            {changing && me.data && <StatusSheet project={p} statuses={me.data.options.project_statuses} onClose={() => setChanging(false)} />}
          </Screen>
        )
      }}
    </Load>
  )
}
