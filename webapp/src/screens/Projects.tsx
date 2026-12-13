import { useQuery } from '@tanstack/react-query'
import { lazy, Suspense, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { api, type Schemas } from '../api/client'
import { t } from '../i18n'
import { CLOSED, upper } from '../lib/status'
import { AddButton, Chips, Empty, Load, Loading, Screen, Search, Tabs } from '../ui/base'
import { ProjectCard } from '../ui/parts'

const Board = lazy(() => import('./Board'))
const s = t.projects

const plain = (text: string) => text.toLowerCase().replace(/['`’‘ʻʼ]/g, '')

export function filterProjects(rows: Schemas['Project'][], text: string, status: string) {
  const words = plain(text).split(/\s+/).filter(Boolean)
  return rows.filter((p) => {
    if (status === 'active' ? CLOSED.includes(p.status) : status !== 'all' && p.status !== status) return false
    const where = plain([p.title, p.client_name, p.type, p.location].join(' '))
    return words.every((word) => where.includes(word))
  })
}

export default function Projects() {
  const me = useQuery({ queryKey: ['me'], queryFn: api.me })
  const projects = useQuery({ queryKey: ['projects'], queryFn: api.projects })
  const [params, setParams] = useSearchParams()
  const [text, setText] = useState('')
  const view = params.get('view') === 'board' ? 'board' : 'list'
  const status = params.get('status') ?? 'active'
  const set = (name: string, value: string) => setParams((old) => (old.set(name, value), old), { replace: true })
  return (
    <Screen title={s.title}>
      <Tabs items={[{ value: 'list', label: s.list }, { value: 'board', label: s.board }]} value={view} onChange={(value) => set('view', value)} />
      <Search value={text} onChange={setText} />
      <Load query={me}>
        {({ options, today }) => (
          <Load query={projects}>
            {(rows) => {
              if (!rows.length) return <Empty title={s.empty} hint={s.emptyHint} />
              if (view === 'board')
                return <Suspense fallback={<Loading />}><Board projects={filterProjects(rows, text, 'all')} statuses={options.project_statuses} today={today} /></Suspense>
              const found = filterProjects(rows, text, status)
              return (
                <>
                  <Chips
                    label={s.status} value={status} onChange={(value) => set('status', value)}
                    items={[{ value: 'active', label: s.active }, { value: 'all', label: t.common.all }, ...options.project_statuses.map((value) => ({ value: value as string, label: upper(value) }))]}
                  />
                  {found.length ? (
                    <div className="flex flex-col gap-2">
                      {found.map((p) => <Link key={p.id} to={`/projects/${p.id}`} className="rounded-2xl bg-card px-4 py-3"><ProjectCard project={p} today={today} /></Link>)}
                    </div>
                  ) : <Empty title={s.nothing} />}
                </>
              )
            }}
          </Load>
        )}
      </Load>
      <AddButton to="/projects/new" label={s.new} />
    </Screen>
  )
}
