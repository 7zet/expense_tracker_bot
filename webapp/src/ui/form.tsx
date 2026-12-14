import { zodResolver } from '@hookform/resolvers/zod'
import { useQuery } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { Controller, useForm } from 'react-hook-form'
import { z } from 'zod'
import { api, ApiError } from '../api/client'
import { t } from '../i18n'
import { digits, parseMoney } from '../lib/format'
import { haptic } from '../telegram'
import { Button, Row, Section, Sheet } from './base'
import { useMainButton } from './native'
import { toast } from './toast'

export type Values = Record<string, string | number | boolean | null>

export type Field = {
  name: string
  label: string
  type?: 'text' | 'tel' | 'area' | 'money' | 'number' | 'date' | 'time' | 'moment' | 'select' | 'switch' | 'project' | 'client'
  options?: (string | { value: string; label: string })[]
  required?: boolean
  hint?: string
  /** Shu maydondan oldin chiqadigan sarlavha */
  group?: string
  max?: string
  /** Boshqa maydonga qarab ko'rsatiladi; yashirin maydon yuborilmaydi */
  when?: (values: Values) => boolean
}

const numeric = (field: Field) => field.type === 'money' || field.type === 'number' || field.type === 'project'

/** Faqat tez ko'rinadigan xatolar: to'liq tekshiruv serverda, bot bilan bitta joyda. */
function schemaOf(fields: Field[]) {
  return z.looseObject({}).superRefine((values, context) => {
    for (const field of fields) {
      if (field.when && !field.when(values as Values)) continue
      const value = values[field.name]
      const empty = value === null || value === undefined || (typeof value === 'string' && !value.trim())
      const fail = (message: string) => context.addIssue({ code: 'custom', path: [field.name], message })
      if (empty) {
        if (field.required) fail(t.common.required)
      } else if (numeric(field) && field.required && !(Number(value) > 0)) fail(t.common.positive)
    }
  })
}

function clean(fields: Field[], values: Values): Values {
  const body: Values = {}
  for (const field of fields) {
    if (field.when && !field.when(values)) continue
    const value = values[field.name]
    body[field.name] = typeof value === 'string' ? value.trim().replace('T', field.type === 'moment' ? ' ' : 'T') || null : (value ?? null)
  }
  return body
}

/** Bir xil so'rov qayta yuborilsa kalit o'zgarmaydi, shunda server ikkinchi yozuv yaratmaydi. */
function useKey() {
  const last = useRef({ body: '', key: '' })
  return (body: Values) => {
    const text = JSON.stringify(body)
    if (last.current.body !== text) last.current = { body: text, key: crypto.randomUUID() }
    return last.current.key
  }
}

type Props = {
  fields: Field[]
  initial: Values
  submitText: string
  onlyChanged?: boolean
  /** O'xshash mijoz topilganda qanday davom etish: tanlangani yoki yangi */
  resolve?: { choose?: (body: Values, id: number) => Values; force: (body: Values) => Values; title: string; forceText: string }
  onSubmit: (body: Values, key: string) => Promise<void>
}

export function Form({ fields, initial, submitText, onlyChanged, resolve, onSubmit }: Props) {
  const form = useForm<Values>({ defaultValues: initial, resolver: zodResolver(schemaOf(fields)) as never })
  const [busy, setBusy] = useState(false)
  const [similar, setSimilar] = useState<{ body: Values; rows: ApiError['candidates'] } | null>(null)
  const running = useRef(false)
  const keyOf = useKey()

  const send = async (body: Values) => {
    if (running.current) return
    running.current = true
    setBusy(true)
    try {
      await onSubmit(body, keyOf(body))
    } catch (error) {
      if (error instanceof ApiError && error.code === 'ambiguous' && resolve) {
        haptic.error()
        setSimilar({ body, rows: error.candidates })
      } else toast.error(error)
    } finally {
      running.current = false
      setBusy(false)
    }
  }

  const submit = form.handleSubmit((values) => {
    let body = clean(fields, values)
    if (onlyChanged) {
      const before = clean(fields, initial)
      body = Object.fromEntries(Object.entries(body).filter(([name, value]) => value !== before[name]))
    }
    return send(body)
  }, () => haptic.error())
  useMainButton(submitText, () => void submit(), busy)

  const values = form.watch()
  return (
    <form onSubmit={(event) => void submit(event)} noValidate>
      <div className="flex flex-col gap-4">
        {fields.filter((field) => !field.when || field.when(values)).map((field) => (
          <Controller
            key={field.name} name={field.name} control={form.control}
            render={({ field: input, fieldState }) => (
              <>
                {field.group && <h2 className="-mb-2 mt-2 px-1 text-sm font-medium text-hint">{field.group}</h2>}
                <Control field={field} value={input.value} onChange={input.onChange} inputRef={input.ref} error={fieldState.error?.message} />
              </>
            )}
          />
        ))}
      </div>
      {/* Klaviaturadagi "Kiritish" ham saqlaydi */}
      <button type="submit" hidden />
      {similar && resolve && (
        <Sheet title={resolve.title} onClose={() => setSimilar(null)}>
          <Section>
            {similar.rows.map((row) => (
              <Row
                key={row.id} title={row.name} note={row.phone}
                onClick={resolve.choose && (() => { setSimilar(null); void send(resolve.choose!(similar.body, row.id)) })}
              />
            ))}
          </Section>
          <Button className="mt-3 w-full" onClick={() => { setSimilar(null); void send(resolve.force(similar.body)) }}>{resolve.forceText}</Button>
        </Sheet>
      )}
    </form>
  )
}

type ControlProps = {
  field: Field; value: Values[string] | undefined; onChange: (value: Values[string]) => void
  inputRef: (element: HTMLElement | null) => void; error?: string
}

function Control({ field, value, onChange, inputRef, error }: ControlProps) {
  const id = `field-${field.name}`
  const look = `min-h-12 w-full rounded-xl bg-card px-4 py-2.5 ${error ? 'outline-2 outline-danger' : ''}`
  const shared = { id, ref: inputRef, className: look, 'aria-invalid': Boolean(error), 'aria-describedby': error || field.hint ? `${id}-note` : undefined }
  const text = typeof value === 'string' ? value : ''
  if (field.type === 'switch')
    return (
      <label className="flex min-h-12 items-center justify-between gap-3 rounded-xl bg-card px-4">
        <span className="py-2">{field.label}{field.hint && <span className="block text-sm text-hint">{field.hint}</span>}</span>
        <input type="checkbox" checked={Boolean(value)} onChange={(event) => onChange(event.target.checked)} className="size-6 shrink-0 accent-accent" />
      </label>
    )
  return (
    <div>
      <label htmlFor={id} className="mb-1 block px-1 text-sm text-hint">{field.label}{field.required && ' *'}</label>
      {field.type === 'area' ? (
        <textarea {...shared} rows={field.name === 'body' ? 8 : 3} value={text} onChange={(event) => onChange(event.target.value)} />
      ) : field.type === 'select' ? (
        <select {...shared} value={text} onChange={(event) => onChange(event.target.value)}>
          {!(field.required && text) && <option value="">{t.common.none}</option>}
          {field.options!.map((option) => (typeof option === 'string' ? { value: option, label: option } : option)).map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
        </select>
      ) : field.type === 'project' ? (
        <ProjectSelect shared={shared} value={value as number | null} onChange={onChange} />
      ) : field.type === 'client' ? (
        <ClientInput shared={shared} value={text} onChange={onChange} />
      ) : field.type === 'money' ? (
        <input {...shared} inputMode="numeric" autoComplete="off" value={typeof value === 'number' ? digits(value) : ''} onChange={(event) => onChange(parseMoney(event.target.value.slice(0, 20)))} />
      ) : field.type === 'number' ? (
        <input {...shared} type="number" inputMode="decimal" step="any" min="0" value={typeof value === 'number' ? value : ''} onChange={(event) => onChange(event.target.value === '' ? null : event.target.valueAsNumber)} />
      ) : (
        <input
          {...shared} type={field.type === 'moment' ? 'datetime-local' : (field.type ?? 'text')} max={field.max} autoComplete="off"
          value={text} onChange={(event) => onChange(event.target.value)}
        />
      )}
      {(error || field.hint) && <p id={`${id}-note`} className={`mt-1 px-1 text-sm ${error ? 'text-danger' : 'text-hint'}`}>{error ?? field.hint}</p>}
    </div>
  )
}

type Shared = { id: string; ref: (element: HTMLElement | null) => void; className: string }

function ProjectSelect({ shared, value, onChange }: { shared: Shared; value: number | null; onChange: (value: number | null) => void }) {
  const projects = useQuery({ queryKey: ['projects'], queryFn: api.projects })
  return (
    <select {...shared} value={value ?? ''} onChange={(event) => onChange(event.target.value ? Number(event.target.value) : null)}>
      <option value="">{t.common.none}</option>
      {projects.data?.map((project) => <option key={project.id} value={project.id}>{project.title}</option>)}
    </select>
  )
}

function ClientInput({ shared, value, onChange }: { shared: Shared; value: string; onChange: (value: string) => void }) {
  const clients = useQuery({ queryKey: ['clients'], queryFn: api.clients })
  return (
    <>
      <input {...shared} list="client-names" autoComplete="off" value={value} onChange={(event) => onChange(event.target.value)} />
      <datalist id="client-names">{clients.data?.map((client) => <option key={client.id} value={client.name} />)}</datalist>
    </>
  )
}
