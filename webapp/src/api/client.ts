import createClient from 'openapi-fetch'
import { t } from '../i18n'
import { tg } from '../telegram'
import type { components, paths } from './schema'

export type Schemas = components['schemas']

export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly candidates: { id: number; name: string; phone: string | null }[] = [],
  ) {
    super(message)
  }
}

async function readError(response: Response): Promise<ApiError> {
  try {
    const { error } = await response.clone().json()
    return new ApiError(error.code, error.message, error.candidates)
  } catch {
    return new ApiError('http', t.errors.unknown)
  }
}

const online = async (request: () => Promise<Response>): Promise<Response> => {
  try {
    return await request()
  } catch {
    throw new ApiError('network', t.errors.network)
  }
}

// Token faqat xotirada turadi: brauzer omborida qolib ketmaydi
let session: Promise<string> | null = null

async function login(): Promise<string> {
  const response = await online(() =>
    fetch('/api/auth/telegram', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ init_data: tg?.initData ?? '' }),
    }),
  )
  if (!response.ok) throw await readError(response)
  return (await response.json()).token
}

function token(): Promise<string> {
  session ??= login().catch((error) => {
    session = null
    throw error
  })
  return session
}

async function authorized(request: Request): Promise<Response> {
  const send = async () => {
    const copy = request.clone()
    copy.headers.set('Authorization', `Bearer ${await token()}`)
    return online(() => fetch(copy))
  }
  const response = await send()
  if (response.status !== 401) return response
  session = null // sessiya tugagan: initData hali yangi bo'lsa, jimgina qayta kiradi
  return send()
}

const http = createClient<paths>({ baseUrl: window.location.origin, fetch: authorized })

async function ok<T>(call: Promise<{ data?: T; response: Response }>): Promise<T> {
  // openapi-fetch xato javob tanasini o'qib bo'ladi, shuning uchun u error'da keladi
  const result = (await call) as { data?: T; error?: { error?: { code: string; message: string; candidates?: [] } } }
  if (result.data !== undefined) return result.data
  const error = result.error?.error
  throw new ApiError(error?.code ?? 'http', error?.message ?? t.errors.unknown, error?.candidates ?? [])
}

/** Hamma sahifani ketma-ket yuklaydi: bitta odamning ro'yxatlari kichik. */
async function all<T>(page: (cursor?: string) => Promise<{ items: T[]; next_cursor: string | null }>): Promise<T[]> {
  const rows: T[] = []
  let cursor: string | undefined
  do {
    const part = await page(cursor)
    rows.push(...part.items)
    cursor = part.next_cursor ?? undefined
  } while (cursor)
  return rows
}

const limit = 200
const byId = (id: number, name: string) => ({ path: { [name]: id } }) as never
const once = (key: string) => ({ header: { 'idempotency-key': key } })

export type MoneyFilter = NonNullable<paths['/api/finance/records']['get']['parameters']['query']>

export const api = {
  me: () => ok(http.GET('/api/me')),
  today: () => ok(http.GET('/api/today')),
  calendar: (from: string, to: string) => ok(http.GET('/api/calendar', { params: { query: { from, to } } })),
  projects: () => all((cursor) => ok(http.GET('/api/projects', { params: { query: { limit, cursor } } }))),
  project: (id: number) => ok(http.GET('/api/projects/{project_id}', { params: { path: { project_id: id } } })),
  setStatus: (project: Schemas['Project'], status: Schemas['Project']['status']) =>
    ok(http.POST('/api/projects/{project_id}/status', {
      params: { path: { project_id: project.id } }, body: { status, updated_at: project.updated_at },
    })),
  clients: () => all((cursor) => ok(http.GET('/api/clients', { params: { query: { limit, cursor } } }))),
  client: (id: number) => ok(http.GET('/api/clients/{client_id}', { params: { path: { client_id: id } } })),
  tasks: () => all((cursor) => ok(http.GET('/api/tasks', { params: { query: { done: true, limit, cursor } } }))),
  completeTask: (id: number, done: boolean) =>
    ok(http.POST('/api/tasks/{task_id}/done', { params: { path: { task_id: id } }, body: { done } })),
  reminders: () => ok(http.GET('/api/reminders')),
  cancelReminder: (id: number) =>
    ok(http.DELETE('/api/reminders/{reminder_id}', { params: { path: { reminder_id: id } } })),
  equipment: () => all((cursor) => ok(http.GET('/api/equipment', { params: { query: { limit, cursor } } }))),
  checklist: () => ok(http.GET('/api/equipment/checklist')),
  files: () => all((cursor) => ok(http.GET('/api/files', { params: { query: { limit, cursor } } }))),
  templates: () => all((cursor) => ok(http.GET('/api/templates', { params: { query: { limit, cursor } } }))),
  fillTemplate: (id: number, project_id: number | null) =>
    ok(http.POST('/api/templates/{template_id}/fill', { params: { path: { template_id: id } }, body: { project_id } })),
  money: (query: MoneyFilter) => ok(http.GET('/api/finance/records', { params: { query } })),
  debts: () => ok(http.GET('/api/finance/debts')),
  debtMessage: (id: number, send: boolean) =>
    ok(http.POST('/api/finance/debts/{project_id}/message', { params: { path: { project_id: id } }, body: { send } })),
  report: (from: string, to: string) => ok(http.GET('/api/reports', { params: { query: { from, to } } })),
  export: (format: 'xlsx' | 'csv' | 'json') => ok(http.POST('/api/export', { body: { format } })),
  settings: (body: Schemas['SettingsPatch']) => ok(http.PATCH('/api/settings', { body })),
  askDelete: (kind: Schemas['DeleteIn']['kind'], id: number) => ok(http.POST('/api/deletes', { body: { kind, id } })),
  confirmDelete: (token: string) =>
    ok(http.POST('/api/deletes/{token}/confirm', { params: { path: { token }, ...once(`delete-${token}`) } })),
  cancelDelete: (token: string) => ok(http.DELETE('/api/deletes/{token}', { params: { path: { token } } })),
}

/** Forma yuboradigan so'rovlar: tanasi forma maydonlaridan yig'iladi, qiymatlarni server tekshiradi. */
type Body = Record<string, unknown>
const create = (path: CreatePath) => (body: Body, key: string) =>
  ok(http.POST(path, { body: body as never, params: once(key) as never }) as Promise<{ data?: unknown; response: Response }>)
const update = (path: UpdatePath, name: string) => (id: number, body: Body) =>
  ok(http.PATCH(path, { body: body as never, params: byId(id, name) }) as Promise<{ data?: unknown; response: Response }>)

type CreatePath =
  | '/api/projects' | '/api/clients' | '/api/tasks' | '/api/reminders' | '/api/equipment' | '/api/files'
  | '/api/templates' | '/api/finance/payments' | '/api/finance/expenses'
type UpdatePath =
  | '/api/projects/{project_id}' | '/api/clients/{client_id}' | '/api/tasks/{task_id}' | '/api/equipment/{equipment_id}'
  | '/api/files/{file_id}' | '/api/templates/{template_id}' | '/api/finance/payments/{payment_id}'
  | '/api/finance/expenses/{expense_id}'

export const writes = {
  project: { create: create('/api/projects'), update: update('/api/projects/{project_id}', 'project_id') },
  client: { create: create('/api/clients'), update: update('/api/clients/{client_id}', 'client_id') },
  task: { create: create('/api/tasks'), update: update('/api/tasks/{task_id}', 'task_id') },
  reminder: { create: create('/api/reminders'), update: null },
  equipment: { create: create('/api/equipment'), update: update('/api/equipment/{equipment_id}', 'equipment_id') },
  file: { create: create('/api/files'), update: update('/api/files/{file_id}', 'file_id') },
  template: { create: create('/api/templates'), update: update('/api/templates/{template_id}', 'template_id') },
  payment: { create: create('/api/finance/payments'), update: update('/api/finance/payments/{payment_id}', 'payment_id') },
  expense: { create: create('/api/finance/expenses'), update: update('/api/finance/expenses/{expense_id}', 'expense_id') },
}
