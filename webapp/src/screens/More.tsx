import { Button, Row, Screen, Section } from '../ui/base'
import { t } from '../i18n'
import { tg } from '../telegram'

const LINKS = ['clients', 'equipment', 'files', 'templates', 'reports', 'settings'] as const

export default function More() {
  return (
    <Screen title={t.more.title}>
      <Section>{LINKS.map((name) => <Row key={name} to={`/${name}`} title={t.more[name]} side={<span className="text-hint">›</span>} />)}</Section>
      <Button onClick={() => tg?.close()}>{t.common.openBot}</Button>
    </Screen>
  )
}
