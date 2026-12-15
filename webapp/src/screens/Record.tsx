/** Barcha yozuv turlarini qo'shish va tahrirlash: bitta ekran, turlar farqi faqat maydonlarda. */
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router'
import { api, ApiError, type Schemas, writes } from '../api/client'
import { t } from '../i18n'
import { money } from '../lib/format'
import { Button, Empty, Load, Screen } from '../ui/base'
import { type Field, Form, type Values } from '../ui/form'
import { useGoBack, useRefresh, useRemove } from '../ui/native'
import { toast } from '../ui/toast'

type Kind = keyof typeof writes
type Row = { id: number; updated_at?: string } & Record<string, unknown>

type Spec = {
  path: string
  newTitle: string
  editTitle: string
  fields: (options: Schemas['Options'], today: string, editing: boolean) => Field[]
  defaults?: (today: string) => Values
  /** Ro'yxatdan kelmagan bo'lsa (sahifa qayta ochilganda) yozuvni topish */
  find?: (id: number) => Promise<unknown>
}

const inList = <T extends { id: number }>(load: () => Promise<T[]>) => async (id: number) => {
  const row = (await load()).find((item) => item.id === id)
  if (!row) throw new ApiError('not_found', t.errors.notFound)
  return row
}

const p = t.projects
const SPECS: Record<Kind, Spec> = {
  project: {
    path: '/projects', newTitle: p.new, editTitle: p.editTitle, find: api.project,
    fields: (options, _, editing) => [
      ...(editing ? [] : [{ name: 'client_name', label: p.client, type: 'client', required: true } as Field, { name: 'client_phone', label: p.phone, type: 'tel' } as Field]),
      { name: 'title', label: t.common.name, required: editing, hint: editing ? undefined : p.titleHint },
      { name: 'type', label: p.type, type: 'select', options: options.project_types, required: true },
      { name: 'shoot_date', label: p.shoot, type: 'date' },
      { name: 'shoot_time', label: p.time, type: 'time' },
      { name: 'location', label: p.location },
      { name: 'price', label: `${p.price}, so'm`, type: 'money' },
      ...(editing ? [] : [
        { name: 'advance', label: `${p.advance}, so'm`, type: 'money' } as Field,
        { name: 'advance_method', label: p.method, type: 'select', options: options.payment_methods, when: (values) => Number(values.advance) > 0 } as Field,
      ]),
      { name: 'deadline', label: p.deadline, type: 'date' },
      { name: 'notes', label: t.common.notes, type: 'area' },
    ],
  },
  client: {
    path: '/clients', newTitle: t.clients.new, editTitle: t.clients.one, find: async (id) => (await api.client(id)).client,
    fields: () => [
      { name: 'name', label: t.clients.name, required: true },
      { name: 'phone', label: t.clients.phone, type: 'tel' },
      { name: 'notes', label: t.common.notes, type: 'area' },
    ],
  },
  payment: {
    path: '/finance', newTitle: t.finance.newIncome, editTitle: t.finance.editIncome, defaults: (today) => ({ paid_on: today }),
    fields: (options, today) => [
      { name: 'amount', label: t.common.amount, type: 'money', required: true },
      { name: 'project_id', label: t.common.project, type: 'project', required: true },
      { name: 'paid_on', label: t.common.date, type: 'date', required: true, max: today },
      { name: 'method', label: p.method, type: 'select', options: options.payment_methods },
      { name: 'notes', label: t.common.notes },
    ],
  },
  expense: {
    path: '/finance', newTitle: t.finance.newExpense, editTitle: t.finance.editExpense, defaults: (today) => ({ spent_on: today }),
    fields: (options, today) => [
      { name: 'amount', label: t.common.amount, type: 'money', required: true },
      { name: 'category', label: t.finance.category, type: 'select', options: options.expense_categories, required: true },
      { name: 'description', label: t.finance.description },
      { name: 'spent_on', label: t.common.date, type: 'date', required: true, max: today },
      { name: 'project_id', label: t.common.project, type: 'project' },
    ],
  },
  task: {
    path: '/calendar?tab=tasks', newTitle: t.calendar.newTask, editTitle: t.calendar.editTask, find: inList(api.tasks),
    fields: () => [
      { name: 'title', label: t.calendar.taskTitle, required: true },
      { name: 'due_date', label: t.calendar.due, type: 'date' },
      { name: 'due_time', label: t.calendar.dueTime, type: 'time', hint: t.calendar.dueTimeHint, when: (values) => Boolean(values.due_date) },
      { name: 'project_id', label: t.common.project, type: 'project' },
    ],
  },
  reminder: {
    path: '/calendar?tab=tasks', newTitle: t.calendar.newReminder, editTitle: '',
    fields: () => [
      { name: 'text', label: t.calendar.reminderText, required: true },
      { name: 'remind_at', label: t.calendar.remindAt, type: 'moment', required: true },
    ],
  },
  equipment: {
    path: '/equipment', newTitle: t.equipment.new, editTitle: t.equipment.one, find: inList(api.equipment),
    defaults: () => ({ status: 'mavjud' }),
    fields: (options) => {
      const away = (values: Values) => values.status !== 'mavjud'
      return [
        { name: 'name', label: t.common.name, required: true },
        { name: 'category', label: t.equipment.category, type: 'select', options: options.equipment_categories, required: true },
        { name: 'status', label: t.equipment.status, type: 'select', options: options.equipment_statuses, required: true },
        { name: 'holder', label: t.equipment.holder, when: away },
        { name: 'return_date', label: t.equipment.returnDate, type: 'date', when: away },
        { name: 'serial', label: t.equipment.serial },
        { name: 'price', label: `${t.equipment.price}, so'm`, type: 'money' },
        { name: 'notes', label: t.common.notes, type: 'area' },
      ]
    },
  },
  file: {
    path: '/files', newTitle: t.files.new, editTitle: t.files.one, find: inList(api.files), defaults: () => ({ has_backup: false }),
    fields: () => [
      { name: 'project_id', label: t.common.project, type: 'project', required: true },
      { name: 'disk', label: t.files.disk, required: true },
      { name: 'path', label: t.files.path },
      { name: 'size_gb', label: t.files.size, type: 'number' },
      { name: 'has_backup', label: t.files.backup, type: 'switch' },
      { name: 'delete_after', label: t.files.deleteAfter, type: 'date' },
    ],
  },
  template: {
    path: '/templates', newTitle: t.templates.new, editTitle: t.templates.one, find: inList(api.templates),
    fields: () => [
      { name: 'name', label: t.common.name, required: true },
      { name: 'body', label: t.templates.body, type: 'area', required: true, hint: t.templates.hint },
    ],
  },
}

/** Moliya ro'yxatidagi qator -> forma maydonlari */
export function moneyState(row: Schemas['MoneyRow']): Row {
  const common = { id: row.id, updated_at: row.updated_at, amount: row.amount, project_id: row.project_id }
  return row.kind === 'payment'
    ? { ...common, paid_on: row.day, method: row.method, notes: row.note }
    : { ...common, spent_on: row.day, category: row.category, description: row.note }
}

function useOptions() {
  return useQuery({ queryKey: ['me'], queryFn: api.me })
}

const RESOLVE = {
  project: {
    choose: ({ client_name: _, client_phone: __, ...body }: Values, id: number) => ({ ...body, client_id: id }),
    force: (body: Values) => ({ ...body, new_client: true }), title: p.similar, forceText: p.newClient,
  },
  client: { force: (body: Values) => ({ ...body, force_new: true }), title: t.clients.similar, forceText: t.clients.addAnyway },
}

/** Server javobidagi ogohlantirish (saqlashga to'sqinlik qilmaydi) */
function noteOf(kind: Kind, saved: unknown): string | null {
  const data = saved as { conflicts?: { title: string }[]; overpaid?: number; created?: boolean }
  if (data.conflicts?.length) return `${t.common.saved}. ${p.conflict}: ${data.conflicts.map((c) => c.title).join(', ')}`
  if (data.overpaid) return `${t.common.saved}. ${t.finance.overpaid} ${money(data.overpaid)}`
  if (kind === 'client' && data.created === false) return t.clients.exists
  return null
}

export function NewRecord({ kind }: { kind: Kind }) {
  const spec = SPECS[kind]
  const me = useOptions()
  const [search] = useSearchParams()
  const goBack = useGoBack()
  const refresh = useRefresh()
  return (
    <Screen title={spec.newTitle}>
      <Load query={me}>
        {(data) => {
          const fields = spec.fields(data.options, data.today, false)
          const project = Number(search.get('project')) || null
          const initial: Values = {
            ...Object.fromEntries(fields.map((field) => [field.name, field.type === 'money' || field.type === 'number' ? null : ''])),
            ...spec.defaults?.(data.today),
            ...(project && { project_id: project }),
            ...(search.get('date') && { [kind === 'project' ? 'shoot_date' : 'due_date']: search.get('date') }),
            ...(search.get('client') && { client_name: search.get('client') }),
          }
          return (
            <Form
              fields={fields} initial={initial} submitText={t.common.add} resolve={kind === 'project' || kind === 'client' ? RESOLVE[kind] : undefined}
              onSubmit={async (body, key) => {
                const saved = await writes[kind].create(body, key)
                const note = noteOf(kind, saved)
                if (note) toast.warn(note)
                else toast.ok(t.common.saved)
                void refresh()
                goBack(spec.path)
              }}
            />
          )
        }}
      </Load>
    </Screen>
  )
}

export function EditRecord({ kind }: { kind: Exclude<Kind, 'reminder'> }) {
  const spec = SPECS[kind]
  const id = Number(useParams().id)
  const passed = useLocation().state as Row | null
  const me = useOptions()
  const client = useQueryClient()
  const navigate = useNavigate()
  const row = useQuery({
    queryKey: ['record', kind, id],
    queryFn: async () => (spec.find ? ((await spec.find(id)) as Row) : passed?.id === id ? passed : null),
    initialData: passed?.id === id ? passed : undefined,
    // Forma ochiq turganda ostidan almashib qolmasin: eskirgani saqlashda bilinadi
    staleTime: Infinity, gcTime: 0, refetchOnWindowFocus: false,
  })
  const goBack = useGoBack()
  const refresh = useRefresh()
  const remove = useRemove()
  return (
    <Screen title={spec.editTitle}>
      <Load query={me}>
        {(data) => (
          <Load query={row}>
            {(record) => {
              if (!record) return <Empty title={t.errors.notFound} />
              const fields = spec.fields(data.options, data.today, true)
              const initial = Object.fromEntries(fields.map((field) => [field.name, record[field.name] ?? (field.type === 'money' || field.type === 'number' || field.type === 'project' ? null : '')])) as Values
              return (
                <>
                  <Form
                    key={record.updated_at} fields={fields} initial={initial} submitText={t.common.save} onlyChanged
                    onSubmit={async (body) => {
                      if (Object.keys(body).length) {
                        try {
                          const saved = await writes[kind].update(id, { ...body, updated_at: record.updated_at })
                          const note = noteOf(kind, saved)
                          if (note) toast.warn(note)
                          else toast.ok(t.common.saved)
                        } catch (error) {
                          if (error instanceof ApiError && error.code === 'conflict') {
                            toast.error(error)
                            await refresh()
                            if (spec.find) client.setQueryData(['record', kind, id], await spec.find(id))
                            else goBack(spec.path)
                            return
                          }
                          throw error
                        }
                        void refresh()
                      }
                      goBack(spec.path)
                    }}
                  />
                  <Button
                    kind="danger"
                    onClick={async () => {
                      if (!(await remove(kind, id))) return
                      // Loyiha va mijozning o'z sahifasi bor: undan ham chiqish kerak
                      if ((kind === 'project' || kind === 'client') && window.history.state?.idx > 1) window.history.go(-2)
                      else if (kind === 'project' || kind === 'client') navigate(spec.path, { replace: true })
                      else goBack(spec.path)
                    }}
                  >
                    {t.common.remove}
                  </Button>
                </>
              )
            }}
          </Load>
        )}
      </Load>
    </Screen>
  )
}
