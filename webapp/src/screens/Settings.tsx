import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import { t } from '../i18n'
import { Load, Screen } from '../ui/base'
import { Form } from '../ui/form'
import { useRefresh } from '../ui/native'
import { toast } from '../ui/toast'

const s = t.settings
const zones = typeof Intl.supportedValuesOf === 'function' ? Intl.supportedValuesOf('timeZone') : []

export default function Settings() {
  const me = useQuery({ queryKey: ['me'], queryFn: api.me })
  const refresh = useRefresh()
  return (
    <Screen title={s.title}>
      <Load query={me}>
        {({ settings }) => (
          <Form
            key={JSON.stringify(settings)} initial={{ ...settings, name: settings.name ?? '' }} submitText={t.common.save} onlyChanged
            fields={[
              { name: 'name', label: s.name },
              { name: 'tz', label: s.tz, type: 'select', required: true, options: [...new Set([settings.tz, ...zones])] },
              { name: 'brief_enabled', label: s.brief, type: 'switch' },
              { name: 'brief_time', label: s.briefTime, type: 'time', required: true, hint: s.hint, when: (values) => Boolean(values.brief_enabled) },
            ]}
            onSubmit={async (body) => {
              if (Object.keys(body).length) await api.settings(body)
              toast.ok(t.common.saved)
              await refresh()
            }}
          />
        )}
      </Load>
    </Screen>
  )
}
