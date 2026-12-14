import { Button, Row, Screen, Section } from '../ui/base'
import { t } from '../i18n'
import { tg } from '../telegram'
import { type Module, useModules } from '../ui/native'

const LINKS = ['clients', 'equipment', 'files', 'templates', 'reports', 'settings'] as const

const MODULES: Partial<Record<(typeof LINKS)[number], Module>> = { equipment: 'equipment', files: 'files', templates: 'templates', reports: 'finance' }

export default function More() {
  const has = useModules()
  const links = LINKS.filter((name) => !MODULES[name] || has(MODULES[name]))
  return (
    <Screen title={t.more.title}>
      <Section>{links.map((name) => <Row key={name} to={`/${name}`} title={t.more[name]} side={<span className="text-hint">›</span>} />)}</Section>
      <Button onClick={() => tg?.close()}>{t.common.openBot}</Button>
    </Screen>
  )
}
