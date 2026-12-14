import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router'
import { api, type Schemas } from '../api/client'
import { t } from '../i18n'
import { addDays, addMonths, longDate, monthGrid, monthName, monthStart, shortDate, WEEK_SHORT, weekStart } from '../lib/format'
import { CLOSED, upper } from '../lib/status'
import { confirm } from '../telegram'
import { AddButton, Badge, Chips, Empty, Load, Row, Screen, Section, Sheet, Tabs } from '../ui/base'
import { useModules, useRefresh } from '../ui/native'
import { ShootRow, TaskRow } from '../ui/parts'
import { toast } from '../ui/toast'

const s = t.calendar
type View = 'month' | 'week' | 'tasks'

export default function Calendar() {
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab')
  const has = useModules()
  const view: View = tab === 'week' || (tab === 'tasks' && has('tasks')) ? tab : 'month'
  const me = useQuery({ queryKey: ['me'], queryFn: api.me })
  return (
    <Screen title={s.title}>
      <Tabs
        value={view} onChange={(value) => setParams({ tab: value }, { replace: true })}
        items={[{ value: 'month', label: s.month }, { value: 'week', label: s.week }, ...(has('tasks') ? [{ value: 'tasks' as const, label: s.tasks }] : [])]}
      />
      <Load query={me}>{({ today }) => (view === 'tasks' ? <Tasks today={today} /> : <Days view={view} today={today} />)}</Load>
    </Screen>
  )
}

const onDay = (data: Schemas['Calendar'], day: string) => ({
  shoots: data.shoots.filter((p) => p.shoot_date === day),
  deadlines: data.deadlines.filter((p) => p.deadline === day),
  tasks: data.tasks.filter((task) => task.due_date === day),
})

/** Tur rang va shakl bilan ajratiladi: rangni ajrata olmagan odam ham farqlaydi */
const MARKS = { shoots: 'rounded-full bg-accent', deadlines: 'rotate-45 bg-expense', tasks: 'h-1 bg-hint' }
const Mark = ({ kind }: { kind: keyof typeof MARKS }) => <span aria-hidden className={`inline-block size-1.5 ${MARKS[kind]}`} />

function Days({ view, today }: { view: 'month' | 'week'; today: string }) {
  const [selected, setSelected] = useState(today)
  const [adding, setAdding] = useState(false)
  const navigate = useNavigate()
  const has = useModules()
  const days = view === 'month' ? monthGrid(selected) : Array.from({ length: 7 }, (_, i) => addDays(weekStart(selected), i))
  const from = days[0]
  const to = days[days.length - 1]
  const query = useQuery({ queryKey: ['calendar', from, to], queryFn: () => api.calendar(from, to), placeholderData: (old) => old })
  const move = (step: number) => {
    if (view === 'week') return setSelected(addDays(selected, step * 7))
    const month = addMonths(selected, step)
    setSelected(month === monthStart(today) ? today : month)
  }
  const title = view === 'month' ? upper(monthName(selected)) : `${shortDate(from)} – ${shortDate(to, today)}`
  return (
    <>
      <div className="flex items-center justify-between rounded-2xl bg-card">
        <button type="button" aria-label={t.common.previous} onClick={() => move(-1)} className="size-12 text-xl">‹</button>
        <button type="button" onClick={() => setSelected(today)} className="min-h-12 flex-1 font-medium">{title}</button>
        <button type="button" aria-label={t.common.next} onClick={() => move(1)} className="size-12 text-xl">›</button>
      </div>
      <Load query={query}>
        {(data) => (
          <>
            {view === 'month' && (
              <div>
                <div className="grid grid-cols-7 rounded-2xl bg-card p-2 text-center">
                  {WEEK_SHORT.map((name) => <span key={name} className="py-1 text-xs text-hint">{name}</span>)}
                  {days.map((day) => {
                    const here = onDay(data, day)
                    const kinds = (Object.keys(MARKS) as (keyof typeof MARKS)[]).filter((kind) => here[kind].length)
                    const count = here.shoots.length + here.deadlines.length + here.tasks.length
                    return (
                      <button
                        key={day} type="button" aria-pressed={day === selected} aria-current={day === today ? 'date' : undefined}
                        aria-label={`${longDate(day)}${count ? `, ${count} ${s.items}` : ''}`} onClick={() => setSelected(day)}
                        className="flex min-h-12 flex-col items-center justify-center gap-1"
                      >
                        <span className={`flex size-8 items-center justify-center rounded-full ${day === selected ? 'bg-accent text-on-accent' : day === today ? 'font-bold text-accent-ink' : day.slice(0, 7) === selected.slice(0, 7) ? '' : 'text-hint opacity-60'}`}>
                          {Number(day.slice(8))}
                        </span>
                        <span className="flex h-1.5 items-center gap-1">{kinds.map((kind) => <Mark key={kind} kind={kind} />)}</span>
                      </button>
                    )
                  })}
                </div>
                <div className="mt-2 flex gap-4 px-1 text-xs text-hint">
                  <span className="flex items-center gap-1.5"><Mark kind="shoots" />{s.shoot}</span>
                  <span className="flex items-center gap-1.5"><Mark kind="deadlines" />{s.deadline}</span>
                  {has('tasks') && <span className="flex items-center gap-1.5"><Mark kind="tasks" />{s.task}</span>}
                </div>
              </div>
            )}
            {(view === 'month' ? [selected] : days).map((day) => <Day key={day} day={day} today={today} data={data} />)}
          </>
        )}
      </Load>
      <AddButton label={t.common.add} onClick={() => setAdding(true)} />
      {adding && (
        <Sheet title={longDate(selected)} onClose={() => setAdding(false)}>
          <Section>
            <Row title={t.projects.one} onClick={() => navigate(`/projects/new?date=${selected}`)} />
            {has('tasks') && <Row title={s.task} onClick={() => navigate(`/tasks/new?date=${selected}`)} />}
            {has('tasks') && <Row title={s.newReminder} onClick={() => navigate('/reminders/new')} />}
          </Section>
        </Sheet>
      )}
    </>
  )
}

function Day({ day, today, data }: { day: string; today: string; data: Schemas['Calendar'] }) {
  const { shoots, deadlines, tasks } = onDay(data, day)
  return (
    <Section title={day === today ? `${longDate(day)} · ${t.common.today.toLowerCase()}` : longDate(day)}>
      {shoots.map((shoot) => <ShootRow key={`s${shoot.id}`} shoot={shoot} />)}
      {deadlines.map((p) => (
        <Row key={`d${p.id}`} to={`/projects/${p.id}`} title={p.title} note={p.client_name} side={<Badge tone={CLOSED.includes(p.status) ? 'good' : day < today ? 'bad' : 'warn'}>{s.deadline}</Badge>} />
      ))}
      {tasks.map((task) => <TaskRow key={`t${task.id}`} task={task} today={today} />)}
      {!shoots.length && !deadlines.length && !tasks.length && <Row title={<span className="text-hint">{s.empty}</span>} />}
    </Section>
  )
}

function Tasks({ today }: { today: string }) {
  const tasks = useQuery({ queryKey: ['tasks'], queryFn: api.tasks })
  const reminders = useQuery({ queryKey: ['reminders'], queryFn: api.reminders })
  const [show, setShow] = useState<'open' | 'all'>('open')
  const [adding, setAdding] = useState(false)
  const navigate = useNavigate()
  const refresh = useRefresh()
  const cancel = async (id: number) => {
    if (!(await confirm(s.cancelReminder))) return
    try {
      await api.cancelReminder(id)
      toast.ok(t.common.removed)
      await refresh()
    } catch (error) {
      toast.error(error)
    }
  }
  return (
    <>
      <Chips label={s.tasks} value={show} onChange={setShow} items={[{ value: 'open', label: t.projects.active }, { value: 'all', label: s.showDone }]} />
      <Load query={tasks}>
        {(rows) => {
          const found = rows.filter((task) => show === 'all' || !task.done_at)
          return found.length ? <Section title={s.tasks}>{found.map((task) => <TaskRow key={task.id} task={task} today={today} />)}</Section> : <Empty title={s.noTasks} />
        }}
      </Load>
      <Load query={reminders}>
        {(rows) => (
          <Section title={s.reminders}>
            {rows.length ? rows.map((r) => (
              <Row
                key={r.id} title={r.text} note={`${shortDate(r.remind_at.slice(0, 10), today)}, ${r.remind_at.slice(11)}`}
                side={<button type="button" className="min-h-11 text-sm font-medium text-danger" onClick={() => void cancel(r.id)}>{t.common.cancel}</button>}
              />
            )) : <Row title={<span className="text-hint">{s.noReminders}</span>} />}
          </Section>
        )}
      </Load>
      <AddButton label={t.common.add} onClick={() => setAdding(true)} />
      {adding && (
        <Sheet title={t.today.quickAdd} onClose={() => setAdding(false)}>
          <Section>
            <Row title={s.task} onClick={() => navigate('/tasks/new')} />
            <Row title={s.newReminder} onClick={() => navigate('/reminders/new')} />
          </Section>
        </Sheet>
      )}
    </>
  )
}
