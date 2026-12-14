import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { api } from '../api/client'
import { t } from '../i18n'
import { money } from '../lib/format'
import { AddButton, Empty, Load, Row, Screen, Search, Section, Stat } from '../ui/base'
import { useModules } from '../ui/native'
import { Phone, ProjectCard } from '../ui/parts'

const s = t.clients
const plain = (text: string) => text.toLowerCase().replace(/['`’‘ʻʼ]/g, '')

export function Clients() {
  const query = useQuery({ queryKey: ['clients'], queryFn: api.clients })
  const [text, setText] = useState('')
  const has = useModules()
  return (
    <Screen title={t.more.clients}>
      <Search value={text} onChange={setText} />
      <Load query={query}>
        {(rows) => {
          const digits = text.replace(/\D/g, '')
          const found = rows.filter((c) => plain(c.name).includes(plain(text.trim())) || (digits && c.phone?.replace(/\D/g, '').includes(digits)))
          if (!found.length) return <Empty title={rows.length ? t.errors.notFound : s.empty} />
          return (
            <Section>
              {found.map((c) => (
                <Row
                  key={c.id} to={`/clients/${c.id}`} title={c.name} note={[c.phone, `${c.projects}\u00a0${s.projects}`].filter(Boolean).join(' · ')}
                  side={has('finance') && <><span>{money(c.total_paid)}</span>{c.total_debt > 0 && <span className="block text-sm text-danger">{s.debt}: {money(c.total_debt)}</span>}</>}
                />
              ))}
            </Section>
          )
        }}
      </Load>
      <AddButton to="/clients/new" label={s.new} />
    </Screen>
  )
}

export function Client() {
  const id = Number(useParams().id)
  const query = useQuery({ queryKey: ['client', id], queryFn: () => api.client(id) })
  const me = useQuery({ queryKey: ['me'], queryFn: api.me })
  const has = useModules()
  return (
    <Load query={query}>
      {({ client, projects, total_paid, total_debt }) => (
        <Screen title={client.name} action={<Link to={`/clients/${id}/edit`} className="flex min-h-11 items-center font-medium text-accent-ink">{t.common.edit}</Link>}>
          {(client.phone || client.notes) && (
            <Section>
              {client.phone && <Row title={client.phone} note={s.phone} side={<Phone number={client.phone} />} />}
              {client.notes && <Row title={<span className="whitespace-pre-wrap">{client.notes}</span>} note={t.common.notes} />}
            </Section>
          )}
          {has('finance') && <div className="grid grid-cols-2 gap-2">
            <Stat label={s.paid} value={total_paid} />
            <Stat label={s.debt} value={total_debt} tone={total_debt ? 'bad' : undefined} />
          </div>}
          <div className="flex items-center justify-between px-1">
            <h2 className="text-sm font-medium text-hint">{t.projects.title}</h2>
            <Link to={`/projects/new?client=${encodeURIComponent(client.name)}`} className="flex min-h-11 items-center text-sm font-medium text-accent-ink">+ {s.newProject}</Link>
          </div>
          {projects.length ? projects.map((p) => (
            <Link key={p.id} to={`/projects/${p.id}`} className="rounded-2xl bg-card px-4 py-3"><ProjectCard project={p} today={me.data?.today ?? p.updated_at.slice(0, 10)} /></Link>
          )) : <Empty title={t.projects.empty} />}
        </Screen>
      )}
    </Load>
  )
}
