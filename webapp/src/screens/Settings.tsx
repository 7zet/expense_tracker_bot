import { useQuery } from '@tanstack/react-query'
import { api, type Schemas } from '../api/client'
import { t } from '../i18n'
import { Load, Screen } from '../ui/base'
import { Form, type Values } from '../ui/form'
import { useRefresh } from '../ui/native'
import { toast } from '../ui/toast'

const s = t.settings
const zones = typeof Intl.supportedValuesOf === 'function' ? Intl.supportedValuesOf('timeZone') : []
const PREFIX = 'module_'

/** Formada har bo'lim alohida kalit: "module_files". Serverga { modules: { files: false } } bo'lib ketadi. */
function toPatch(values: Values): Schemas['SettingsPatch'] {
  const entries = Object.entries(values)
  const modules = entries.filter(([name]) => name.startsWith(PREFIX)).map(([name, on]) => [name.slice(PREFIX.length), on])
  return {
    ...Object.fromEntries(entries.filter(([name]) => !name.startsWith(PREFIX))),
    ...(modules.length ? { modules: Object.fromEntries(modules) } : {}),
  }
}

export default function Settings() {
  const me = useQuery({ queryKey: ['me'], queryFn: api.me })
  const refresh = useRefresh()
  return (
    <Screen title={s.title}>
      <Load query={me}>
        {({ settings: { modules, ...settings }, options }) => (
          <Form
            key={JSON.stringify([settings, modules])} submitText={t.common.save} onlyChanged
            initial={{ ...settings, name: settings.name ?? '', ...Object.fromEntries(Object.entries(modules).map(([key, on]) => [`${PREFIX}${key}`, on])) }}
            fields={[
              { name: 'name', label: s.name },
              { name: 'tz', label: s.tz, type: 'select', required: true, options: [...new Set([settings.tz, ...zones])] },
              { name: 'language', label: s.language, type: 'select', required: true, hint: s.languageHint, options: options.languages.map((value) => ({ value, label: s.languages[value] })) },
              { name: 'brief_enabled', label: s.brief, type: 'switch' },
              { name: 'brief_time', label: s.briefTime, type: 'time', required: true, hint: s.hint, when: (values) => Boolean(values.brief_enabled) },
              { name: 'calls_enabled', label: s.calls, type: 'switch', hint: s.callsHint },
              ...options.modules.map((module, index) => ({
                name: `${PREFIX}${module.key}`, label: module.title, hint: module.hint, type: 'switch' as const, group: index ? undefined : s.modules,
              })),
            ]}
            onSubmit={async (body) => {
              if (Object.keys(body).length) await api.settings(toPatch(body))
              toast.ok(t.common.saved)
              await refresh()
            }}
          />
        )}
      </Load>
    </Screen>
  )
}
