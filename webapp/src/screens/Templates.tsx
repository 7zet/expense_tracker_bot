import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router'
import { api, type Schemas } from '../api/client'
import { t } from '../i18n'
import { AddButton, Button, Empty, Load, Screen, Sheet } from '../ui/base'
import { copy } from '../ui/native'

const s = t.templates

export default function Templates() {
  const query = useQuery({ queryKey: ['templates'], queryFn: api.templates })
  const [filling, setFilling] = useState<Schemas['Template'] | null>(null)
  const navigate = useNavigate()
  return (
    <Screen title={t.more.templates}>
      <Load query={query}>
        {(rows) => rows.length ? rows.map((row) => (
          <article key={row.id} className="rounded-2xl bg-card p-4">
            <h2 className="font-medium">{row.name}</h2>
            <p className="mt-1 mb-3 line-clamp-4 text-sm whitespace-pre-wrap text-hint">{row.body}</p>
            <div className="flex gap-2">
              <Button className="flex-1" onClick={() => setFilling(row)}>{s.fill}</Button>
              <Button onClick={() => navigate(`/templates/${row.id}/edit`, { state: row })}>{t.common.edit}</Button>
            </div>
          </article>
        )) : <Empty title={s.empty} />}
      </Load>
      <AddButton to="/templates/new" label={s.new} />
      {filling && <Fill template={filling} onClose={() => setFilling(null)} />}
    </Screen>
  )
}

function Fill({ template, onClose }: { template: Schemas['Template']; onClose: () => void }) {
  const projects = useQuery({ queryKey: ['projects'], queryFn: api.projects })
  const [project, setProject] = useState<number | null>(null)
  const filled = useQuery({
    queryKey: ['filled', template.id, project], queryFn: () => api.fillTemplate(template.id, project), placeholderData: (old) => old,
  })
  return (
    <Sheet title={template.name} onClose={onClose}>
      <select
        aria-label={s.choose} value={project ?? ''} onChange={(event) => setProject(Number(event.target.value) || null)}
        className="mb-3 min-h-12 w-full rounded-xl bg-card px-4"
      >
        <option value="">{s.choose}</option>
        {projects.data?.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
      </select>
      <Load query={filled}>
        {({ text, missing }) => (
          <>
            <p className="rounded-2xl bg-card p-4 whitespace-pre-wrap">{text}</p>
            {missing.length > 0 && <p className="mt-2 px-1 text-sm text-warn">{s.missing} {missing.join(', ')}</p>}
            <Button kind="main" className="mt-4 w-full" disabled={filled.isPlaceholderData} onClick={() => void copy(text)}>{t.common.copy}</Button>
          </>
        )}
      </Load>
    </Sheet>
  )
}
