import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router'
import { api } from '../api/client'
import { t } from '../i18n'
import { dueText, longDate } from '../lib/format'
import { dueTone } from '../lib/status'
import { AddButton, Badge, Empty, Load, Row, Screen, Section, Sheet, Stat } from '../ui/base'
import { useModules } from '../ui/native'
import { ShootRow, TaskRow } from '../ui/parts'

const s = t.today

export default function Today() {
  const query = useQuery({ queryKey: ['today'], queryFn: api.today })
  const [adding, setAdding] = useState(false)
  const navigate = useNavigate()
  const has = useModules()
  return (
    <Screen title={query.data ? longDate(query.data.date) : s.month}>
      <Load query={query}>
        {(data) => {
          const files = [
            ...data.files.to_delete.map((file) => ({ file, text: s.toDelete })),
            ...data.files.no_backup.map((file) => ({ file, text: s.noBackup })),
          ]
          const nothing = ![data.shoots, data.deadlines, data.waiting, data.tasks, data.reminders, data.returns, files].some((list) => list.length)
          return (
            <>
              {nothing && <Empty title={s.empty} hint={s.emptyHint} />}
              {data.shoots.length > 0 && <Section title={s.shoots}>{data.shoots.map((shoot) => <ShootRow key={shoot.id} shoot={shoot} />)}</Section>}
              {data.deadlines.length > 0 && (
                <Section title={s.deadlines}>
                  {data.deadlines.map((p) => (
                    <Row key={p.id} to={`/projects/${p.id}`} title={p.title} note={p.status} side={<Badge tone={dueTone(p.days_left)}>{dueText(p.days_left)}</Badge>} />
                  ))}
                </Section>
              )}
              {data.tasks.length > 0 && <Section title={s.tasks}>{data.tasks.map((task) => <TaskRow key={task.id} task={task} today={data.date} />)}</Section>}
              {data.reminders.length > 0 && (
                <Section title={s.reminders}>
                  {data.reminders.map((r) => <Row key={r.id} to="/calendar?tab=tasks" title={r.text} side={r.remind_at.slice(11)} />)}
                </Section>
              )}
              {data.waiting.length > 0 && (
                <Section title={s.waiting}>
                  {data.waiting.map((p) => <Row key={p.id} to={`/projects/${p.id}`} title={p.title} note={p.client_name} />)}
                </Section>
              )}
              {data.returns.length > 0 && (
                <Section title={s.returns}>
                  {data.returns.map((item) => (
                    <Row
                      key={item.id} to={`/equipment/${item.id}/edit`} title={item.name} note={[item.status, item.holder].filter(Boolean).join(', ')}
                      side={<Badge tone={dueTone(item.days_left)}>{dueText(item.days_left)}</Badge>}
                    />
                  ))}
                </Section>
              )}
              {files.length > 0 && (
                <Section title={s.files}>
                  {files.map(({ file, text }) => <Row key={file.id} to={`/files/${file.id}/edit`} title={file.project_title} note={`${file.disk}: ${text}`} />)}
                </Section>
              )}
              {has('finance') && <section>
                <h2 className="mb-1.5 px-1 text-sm font-medium text-hint">{s.month}</h2>
                <div className="grid grid-cols-2 gap-2">
                  <Stat label={s.income} value={data.month.income} />
                  <Stat label={s.expense} value={data.month.expense} />
                  <Stat label={s.net} value={data.month.net} tone={data.month.net < 0 ? 'bad' : 'good'} />
                  <button type="button" className="text-left" onClick={() => navigate('/finance?tab=debts')}>
                    <Stat label={`${s.debt} (${data.debt_count})`} value={data.debt_total} />
                  </button>
                </div>
              </section>}
            </>
          )
        }}
      </Load>
      <AddButton label={t.common.add} onClick={() => setAdding(true)} />
      {adding && (
        <Sheet title={s.quickAdd} onClose={() => setAdding(false)}>
          <Section>
            {has('finance') && <Row title={t.finance.expense} onClick={() => navigate('/finance/expense/new')} />}
            {has('finance') && <Row title={t.finance.income} onClick={() => navigate('/finance/payment/new')} />}
            <Row title={t.projects.one} onClick={() => navigate('/projects/new')} />
            {has('tasks') && <Row title={t.calendar.task} onClick={() => navigate('/tasks/new')} />}
            {has('tasks') && <Row title={t.calendar.newReminder} onClick={() => navigate('/reminders/new')} />}
          </Section>
        </Sheet>
      )}
    </Screen>
  )
}
