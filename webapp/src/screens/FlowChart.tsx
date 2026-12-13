import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { Schemas } from '../api/client'
import { t } from '../i18n'
import { compactMoney, money, monthName } from '../lib/format'

type Props = { flow: Schemas['FlowPoint'][]; by: 'day' | 'month'; label: (period: string) => string }
const SERIES = [['income', t.finance.income, 'bg-income'], ['expense', t.finance.expense, 'bg-expense']] as const
const tick = { fill: 'var(--hint)', fontSize: 11 }

export default function FlowChart({ flow, by, label }: Props) {
  return (
    <div className="p-3">
      <div className="mb-2 flex gap-4 px-1 text-sm">
        {SERIES.map(([key, name, color]) => <span key={key} className="flex items-center gap-1.5"><span aria-hidden className={`size-2.5 rounded-sm ${color}`} />{name}</span>)}
      </div>
      <ResponsiveContainer width="100%" height={220}>
        <BarChart data={flow} barGap={2} barCategoryGap="20%" margin={{ top: 4, right: 4, bottom: 0, left: 0 }}>
          <CartesianGrid vertical={false} stroke="var(--line)" />
          <XAxis
            dataKey="period" tick={tick} tickLine={false} axisLine={{ stroke: 'var(--line)' }} minTickGap={12}
            tickFormatter={(period: string) => (by === 'month' ? monthName(period).slice(0, 3) : String(Number(period.slice(8))))}
          />
          <YAxis width={58} tick={tick} tickLine={false} axisLine={false} tickCount={4} tickFormatter={(value: number) => (value ? compactMoney(value) : '0')} />
          <Tooltip
            cursor={{ fill: 'var(--line)' }} isAnimationActive={false}
            content={({ active, payload, label: period }) => active && payload?.length ? (
              <div className="rounded-xl bg-bg px-3 py-2 text-sm shadow-lg">
                <div className="font-medium">{label(String(period))}</div>
                {SERIES.map(([key, name, color]) => (
                  <div key={key} className="flex items-center gap-1.5"><span aria-hidden className={`size-2 rounded-sm ${color}`} />{name}: {money(Number(payload[0].payload[key]))}</div>
                ))}
              </div>
            ) : null}
          />
          <Bar dataKey="income" fill="var(--income)" radius={[4, 4, 0, 0]} maxBarSize={20} isAnimationActive={false} />
          <Bar dataKey="expense" fill="var(--expense)" radius={[4, 4, 0, 0]} maxBarSize={20} isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  )
}
