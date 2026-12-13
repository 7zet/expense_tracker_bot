import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from '../api/client'
import { t } from '../i18n'
import { groupBy, shortDate } from '../lib/format'
import { AddButton, Badge, Empty, Load, Row, Screen, Search, Section } from '../ui/base'

const s = t.files
const size = (gb: number) => `${String(Math.round(gb * 10) / 10).replace('.', ',')} GB`

export default function Files() {
  const query = useQuery({ queryKey: ['files'], queryFn: api.files })
  const me = useQuery({ queryKey: ['me'], queryFn: api.me })
  const [text, setText] = useState('')
  return (
    <Screen title={t.more.files}>
      <Search value={text} onChange={setText} />
      <Load query={query}>
        {(rows) => {
          const found = rows.filter((f) => [f.disk, f.path, f.project_title, f.client_name].join(' ').toLowerCase().includes(text.trim().toLowerCase()))
          if (!found.length) return <Empty title={rows.length ? t.errors.notFound : s.empty} />
          return [...groupBy(found, (f) => f.disk)].map(([disk, files]) => {
            const total = files.reduce((sum, f) => sum + (f.size_gb ?? 0), 0)
            return (
              <Section key={disk} title={total ? `${disk} · ${size(total)}` : disk}>
                {files.map((f) => (
                  <Row
                    key={f.id} to={`/files/${f.id}/edit`} state={f} title={f.project_title}
                    note={[f.path, f.size_gb && size(f.size_gb), f.delete_after && `${s.deleteOn}: ${shortDate(f.delete_after, me.data?.today)}`].filter(Boolean).join(' · ')}
                    side={<Badge tone={f.has_backup ? 'good' : 'warn'}>{f.has_backup ? s.hasBackup : s.noBackup}</Badge>}
                  />
                ))}
              </Section>
            )
          })
        }}
      </Load>
      <AddButton to="/files/new" label={s.new} />
    </Screen>
  )
}
