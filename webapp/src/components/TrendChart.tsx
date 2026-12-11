import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import type { Summary } from "../api/schemas";
import { useI18n } from "../i18n";
import { formatDay } from "../lib/dates";
import { formatCompact, formatMoney, toChartNumber } from "../lib/money";
import { Card } from "./common";

/** Daily expenses: one series, so no legend; exact amounts in the tooltip. */
export default function TrendChart({ summary }: { summary: Summary }) {
  const { lang, t } = useI18n();
  const data = summary.daily.map((d) => ({
    day: d.date,
    value: toChartNumber(d.expense_minor, summary.currency),
    minor: d.expense_minor,
  }));
  const year = Number(data[0]?.day.slice(0, 4));
  return (
    <Card title={t("trend_title")}>
      <div className="chart" aria-hidden="true">
        <ResponsiveContainer width="100%" height={180}>
          <BarChart data={data} margin={{ top: 8, right: 4, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--grid)" />
            <XAxis
              dataKey="day"
              tickFormatter={(day: string) => String(Number(day.slice(8)))}
              tick={{ fill: "var(--hint)", fontSize: 11 }}
              axisLine={false}
              tickLine={false}
              minTickGap={8}
            />
            <YAxis
              width={44}
              tick={{ fill: "var(--hint)", fontSize: 11 }}
              axisLine={false}
              tickLine={false}
              tickFormatter={(v: number) =>
                formatCompact(String(Math.round(v * 100)), summary.currency, lang)
              }
            />
            <Tooltip
              cursor={{ fill: "var(--cursor)" }}
              contentStyle={{ background: "var(--bg)", border: "1px solid var(--grid)", borderRadius: 8 }}
              labelStyle={{ color: "var(--text)" }}
              itemStyle={{ color: "var(--text)" }}
              labelFormatter={(day) => (typeof day === "string" ? formatDay(day, lang, year) : "")}
              formatter={(_value, _name, item) => [
                formatMoney((item.payload as { minor: string }).minor, summary.currency, lang),
                t("expenses"),
              ]}
            />
            <Bar dataKey="value" fill="var(--accent)" radius={[4, 4, 0, 0]} maxBarSize={18} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </Card>
  );
}
