import { useQuery } from '@tanstack/react-query'
import { lazy, Suspense, useEffect } from 'react'
import { Link, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router'
import { api } from './api/client'
import { t } from './i18n'
import { Button, Empty, Failed, Loading, Screen } from './ui/base'
import { type Module, useBackButton, useGoBack, useModules } from './ui/native'
import { Toaster } from './ui/toast'
import Today from './screens/Today'

const loaders: (() => Promise<unknown>)[] = []
/** Ekran alohida faylda: birinchi ochilish tez bo'ladi, qolganlari bo'sh paytda yuklab qo'yiladi */
function ahead<T>(load: () => Promise<T>): () => Promise<T> {
  loaders.push(load)
  return load
}
const Projects = lazy(ahead(() => import('./screens/Projects')))
const Project = lazy(ahead(() => import('./screens/Project')))
const Finance = lazy(ahead(() => import('./screens/Finance')))
const Calendar = lazy(ahead(() => import('./screens/Calendar')))
const More = lazy(ahead(() => import('./screens/More')))
const Clients = lazy(ahead(() => import('./screens/Clients').then((m) => ({ default: m.Clients }))))
const Client = lazy(ahead(() => import('./screens/Clients').then((m) => ({ default: m.Client }))))
const Equipment = lazy(ahead(() => import('./screens/Equipment')))
const Files = lazy(ahead(() => import('./screens/Files')))
const Templates = lazy(ahead(() => import('./screens/Templates')))
const Reports = lazy(ahead(() => import('./screens/Reports')))
const Settings = lazy(ahead(() => import('./screens/Settings')))
const NewRecord = lazy(ahead(() => import('./screens/Record').then((m) => ({ default: m.NewRecord }))))
const EditRecord = lazy(ahead(() => import('./screens/Record').then((m) => ({ default: m.EditRecord }))))

const RECORDS = [
  ['project', '/projects'], ['client', '/clients'], ['payment', '/finance/payment'], ['expense', '/finance/expense'],
  ['task', '/tasks'], ['equipment', '/equipment'], ['file', '/files'], ['template', '/templates'],
] as const

const stroke = { fill: 'none', stroke: 'currentColor', strokeWidth: 1.8, strokeLinecap: 'round', strokeLinejoin: 'round' } as const
const TABS = [
  { to: '/', name: 'today', icon: 'M4 11 12 4l8 7v8a1 1 0 0 1-1 1h-4v-6H9v6H5a1 1 0 0 1-1-1z' },
  { to: '/projects', name: 'projects', icon: 'M4 7a1 1 0 0 1 1-1h9a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1zM15 11l5-3v8l-5-3' },
  { to: '/finance', name: 'finance', icon: 'M4 8a2 2 0 0 1 2-2h12v3M4 8v9a2 2 0 0 0 2 2h13a1 1 0 0 0 1-1v-8a1 1 0 0 0-1-1H5M16 14h.01' },
  { to: '/calendar', name: 'calendar', icon: 'M5 6h14a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1zM4 10h16M8 4v4M16 4v4' },
  { to: '/more', name: 'more', icon: 'M5 7h14M5 12h14M5 17h14' },
] as const

/** Sahifa qaysi bo'limga tegishli: orqaga tugmasi va pastdagi belgi shunga qaraydi */
export function sectionOf(path: string): (typeof TABS)[number]['to'] {
  if (path === '/') return '/'
  if (path.startsWith('/projects')) return '/projects'
  if (path.startsWith('/finance')) return '/finance'
  if (/^\/(calendar|tasks|reminders)/.test(path)) return '/calendar'
  return '/more'
}

/** Sahifa qaysi bo'limga qarashli. Bo'lim o'chirilgan bo'lsa, eski havoladan ham ochilmaydi. */
function moduleOf(path: string): Module | null {
  if (/^\/(finance|reports)/.test(path)) return 'finance'
  if (/^\/(tasks|reminders)/.test(path)) return 'tasks'
  return (['equipment', 'files', 'templates'] as const).find((name) => path.startsWith(`/${name}`)) ?? null
}

function Disabled() {
  const navigate = useNavigate()
  return (
    <Screen title={t.settings.modules}>
      <Empty title={t.settings.offTitle} hint={t.settings.offHint} />
      <Button onClick={() => navigate('/settings')}>{t.settings.open}</Button>
    </Screen>
  )
}

function TabBar({ current }: { current: string }) {
  const has = useModules()
  return (
    <nav className="fixed inset-x-0 bottom-0 z-20 border-t border-line bg-bar" style={{ paddingBottom: 'var(--safe-bottom)' }}>
      <div className="mx-auto flex max-w-2xl">
        {TABS.filter((tab) => tab.name !== 'finance' || has('finance')).map((tab) => (
          <Link key={tab.to} to={tab.to} aria-current={tab.to === current ? 'page' : undefined} className={`flex min-h-14 flex-1 flex-col items-center justify-center gap-0.5 text-[11px] font-medium ${tab.to === current ? 'text-accent-ink' : 'text-hint'}`}>
            <svg aria-hidden viewBox="0 0 24 24" className="size-6" {...stroke}><path d={tab.icon} /></svg>
            {t.tabs[tab.name]}
          </Link>
        ))}
      </div>
    </nav>
  )
}

export function Outside() {
  return <div className="pt-16"><Screen title="Videograf"><Empty title={t.errors.outsideTitle} hint={t.errors.outside} /></Screen></div>
}

export function App() {
  const { pathname } = useLocation()
  const me = useQuery({ queryKey: ['me'], queryFn: api.me })
  const has = useModules()
  const goBack = useGoBack()
  const module = moduleOf(pathname)
  const disabled = module !== null && !has(module)
  const section = sectionOf(pathname)
  const isTab = TABS.some((tab) => tab.to === pathname)
  // Formada pastda Telegram'ning "Saqlash" tugmasi turadi
  const isForm = !disabled && (/\/(new|edit)$/.test(pathname) || pathname === '/settings')
  useBackButton(!isTab, () => goBack(section))
  useEffect(() => {
    // Qavs kerak: yangi brauzerlarda scrollTo Promise qaytaradi, React uni tozalash funksiyasi deb o'ylaydi
    window.scrollTo(0, 0)
  }, [pathname])
  const ready = Boolean(me.data)
  useEffect(() => {
    if (!ready) return
    const timer = setTimeout(() => loaders.forEach((load) => void load().catch(() => {})), 1500)
    return () => clearTimeout(timer)
  }, [ready])
  if (me.error && !me.data)
    return <div style={{ paddingTop: 'var(--safe-top)' }}><Screen title={t.errors.denied}><Failed error={me.error} retry={() => void me.refetch()} /></Screen></div>
  return (
    <div style={{ paddingTop: 'var(--safe-top)', paddingBottom: isForm ? '2rem' : 'calc(9rem + var(--safe-bottom))' }}>
      <Suspense fallback={<div className="p-4"><Loading /></div>}>
        {disabled ? <Disabled /> : <Routes>
          <Route path="/" element={<Today />} />
          <Route path="/projects" element={<Projects />} />
          <Route path="/projects/:id" element={<Project />} />
          <Route path="/finance" element={<Finance />} />
          <Route path="/calendar" element={<Calendar />} />
          <Route path="/more" element={<More />} />
          <Route path="/clients" element={<Clients />} />
          <Route path="/clients/:id" element={<Client />} />
          <Route path="/equipment" element={<Equipment />} />
          <Route path="/files" element={<Files />} />
          <Route path="/templates" element={<Templates />} />
          <Route path="/reports" element={<Reports />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="/reminders/new" element={<NewRecord kind="reminder" />} />
          {RECORDS.flatMap(([kind, path]) => [
            <Route key={`${kind}-new`} path={`${path}/new`} element={<NewRecord key={kind} kind={kind} />} />,
            <Route key={`${kind}-edit`} path={`${path}/:id/edit`} element={<EditRecord key={kind} kind={kind} />} />,
          ])}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>}
      </Suspense>
      {!isForm && <TabBar current={section} />}
      <Toaster />
    </div>
  )
}
