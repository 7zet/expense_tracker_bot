import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useSearchParams } from 'react-router'
import { api } from '../api/client'
import { t } from '../i18n'
import { groupBy, longDate, shortDate } from '../lib/format'
import { upper } from '../lib/status'
import { haptic } from '../telegram'
import { AddButton, Badge, Check, Empty, Load, Row, Screen, Section, Tabs } from '../ui/base'
import { ShootRow } from '../ui/parts'

const s = t.equipment

export default function Equipment() {
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') === 'checklist' ? 'checklist' : 'list'
  return (
    <Screen title={t.more.equipment}>
      <Tabs value={tab} onChange={(value) => setParams({ tab: value }, { replace: true })} items={[{ value: 'list', label: s.list }, { value: 'checklist', label: s.checklist }]} />
      {tab === 'list' ? <List /> : <Checklist />}
    </Screen>
  )
}

function List() {
  const query = useQuery({ queryKey: ['equipment'], queryFn: api.equipment })
  const me = useQuery({ queryKey: ['me'], queryFn: api.me })
  const today = me.data?.today
  return (
    <>
      <Load query={query}>
        {(rows) => rows.length ? [...groupBy(rows, (row) => row.category)].map(([category, items]) => (
          <Section key={category} title={upper(category)}>
            {items.map((item) => {
              const late = today && item.return_date && item.return_date < today
              return (
                <Row
                  key={item.id} to={`/equipment/${item.id}/edit`} state={item} title={item.name}
                  note={[item.holder, item.return_date && `${s.returnDate}: ${shortDate(item.return_date, today)}`].filter(Boolean).join(' · ')}
                  side={<Badge tone={late ? 'bad' : item.status === 'mavjud' ? 'good' : 'warn'}>{item.status}</Badge>}
                />
              )
            })}
          </Section>
        )) : <Empty title={s.empty} />}
      </Load>
      <AddButton to="/equipment/new" label={s.new} />
    </>
  )
}

/** Belgilar shu ekranda turadi: har s'yomka uchun ro'yxat yangidan boshlanadi. */
function Checklist() {
  const query = useQuery({ queryKey: ['checklist'], queryFn: api.checklist })
  const [done, setDone] = useState<ReadonlySet<string>>(new Set())
  const line = (key: string, text: string) => (
    <label key={key} className="flex min-h-12 items-center gap-3 px-4 py-2">
      <Check
        checked={done.has(key)} label={text}
        onChange={(checked) => {
          haptic.select()
          const next = new Set(done)
          if (checked) next.add(key)
          else next.delete(key)
          setDone(next)
        }}
      />
      <span className={done.has(key) ? 'text-hint line-through' : ''}>{text}</span>
    </label>
  )
  return (
    <Load query={query}>
      {(data) => (
        <>
          <Section title={`${s.tomorrow}: ${longDate(data.date)}`}>
            {data.shoots.length ? data.shoots.map((shoot) => <ShootRow key={shoot.id} shoot={shoot} />) : <Row title={<span className="text-hint">{s.noShoots}</span>} />}
          </Section>
          <Section title={s.steps}>{data.steps.map((step) => line(`step-${step}`, step))}</Section>
          {data.equipment.length > 0 && <Section title={s.take}>{data.equipment.map((item) => line(`item-${item.id}`, item.name))}</Section>}
        </>
      )}
    </Load>
  )
}
