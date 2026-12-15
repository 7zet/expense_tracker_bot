import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api, type Schemas } from '../api/client'
import { t } from '../i18n'
import { money, shortDate } from '../lib/format'
import { statusTone, upper } from '../lib/status'
import { haptic } from '../telegram'
import { Badge, Check, Row, Section, Sheet } from './base'
import { useModules, useRefresh } from './native'
import { toast } from './toast'

type Project = Schemas['Project']

export const Phone = ({ number }: { number: string }) => (
  <a href={`tel:${number.replace(/[^\d+]/g, '')}`} className="flex min-h-11 items-center font-medium text-accent-ink">{t.common.call}</a>
)

export const ShootRow = ({ shoot }: { shoot: Project }) => (
  <div className="flex items-center pr-4">
    <div className="min-w-0 flex-1">
      <Row
        to={`/projects/${shoot.id}`} title={<span className="font-medium">{shoot.title}</span>}
        note={[shoot.shoot_time ?? t.today.noTime, shoot.location, shoot.client_name].filter(Boolean).join(' · ')}
      />
    </div>
    {shoot.client_phone && <Phone number={shoot.client_phone} />}
  </div>
)

export function TaskRow({ task, today }: { task: Schemas['Task']; today: string }) {
  const refresh = useRefresh()
  const done = useMutation({
    mutationFn: (value: boolean) => api.completeTask(task.id, value),
    onSuccess: (_, value) => {
      if (value) haptic.success()
      return refresh()
    },
    onError: toast.error,
  })
  // Javob kelguncha ham belgi bosilgan holatda ko'rinadi
  const checked = done.isPending ? done.variables : Boolean(task.done_at)
  const late = !checked && task.due_date !== null && task.due_date < today
  return (
    <div className="flex items-center pl-4">
      <Check checked={checked} label={task.title} onChange={(value) => done.mutate(value)} />
      <div className="min-w-0 flex-1">
        <Row
          to={`/tasks/${task.id}/edit`} state={task}
          title={<span className={checked ? 'text-hint line-through' : ''}>{task.title}</span>}
          note={task.due_date && <span className={late ? 'text-danger' : ''}>{shortDate(task.due_date, today)}{task.due_time && `, ${task.due_time}`}{late && `, ${t.calendar.late}`}</span>}
        />
      </div>
    </div>
  )
}

/** Holatni darhol ekranda o'zgartiradi, server rad etsa qaytaradi. */
export function useSetStatus() {
  const client = useQueryClient()
  const refresh = useRefresh()
  return useMutation({
    mutationFn: ({ project, status }: { project: Project; status: Project['status'] }) => api.setStatus(project, status),
    onMutate: async ({ project, status }) => {
      await client.cancelQueries({ queryKey: ['projects'] })
      const before = client.getQueryData<Project[]>(['projects'])
      client.setQueryData<Project[]>(['projects'], (rows) => rows?.map((row) => (row.id === project.id ? { ...row, status } : row)))
      return before
    },
    onSuccess: () => haptic.success(),
    onError: (error, _, before) => {
      client.setQueryData(['projects'], before)
      toast.error(error)
    },
    onSettled: () => void refresh(),
  })
}

export function StatusSheet({ project, statuses, onClose }: { project: Project; statuses: Project['status'][]; onClose: () => void }) {
  const change = useSetStatus()
  return (
    <Sheet title={t.projects.change} onClose={onClose}>
      <Section>
        {statuses.map((status) => (
          <Row
            key={status} title={upper(status)} side={status === project.status && '✓'}
            onClick={() => {
              if (status !== project.status) change.mutate({ project, status })
              onClose()
            }}
          />
        ))}
      </Section>
    </Sheet>
  )
}

export function ProjectCard({ project, today }: { project: Project; today: string }) {
  const has = useModules()
  const progress = has('finance') && project.price ? Math.min(100, Math.round((project.paid * 100) / project.price)) : null
  const day = project.shoot_date ?? project.deadline
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-start justify-between gap-2">
        <span className="min-w-0 font-medium break-words">{project.title}</span>
        <Badge tone={statusTone(project.status)}>{project.status}</Badge>
      </div>
      <div className="text-sm text-hint">
        {[project.client_name, day && `${project.shoot_date ? t.projects.shoot : t.projects.deadline}: ${shortDate(day, today)}`].filter(Boolean).join(' · ')}
      </div>
      {progress !== null && project.status !== 'bekor qilindi' && (
        <div className="flex items-center gap-3 text-sm">
          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-ink/10" role="img" aria-label={`${t.projects.paid}: ${progress}%`}>
            <div className="h-full rounded-full bg-accent" style={{ width: `${progress}%` }} />
          </div>
          <span className={project.debt ? '' : 'text-good'}>{project.debt ? `${t.projects.debt}: ${money(project.debt)}` : t.projects.paid}</span>
        </div>
      )}
    </div>
  )
}
