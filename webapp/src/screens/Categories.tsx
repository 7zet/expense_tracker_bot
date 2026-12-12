import { useState } from "react";
import { Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";

import type { Period } from "../api/client";
import type { Kind, Space } from "../api/schemas";
import { BudgetBar } from "../components/BudgetBar";
import { Card, ErrorView, Loading, Segmented } from "../components/common";
import { useApp } from "../context";
import { useI18n } from "../i18n";
import { categoryName } from "../lib/labels";
import { formatMoney, formatShare, shareTenths, toChartNumber } from "../lib/money";
import { currentScheme } from "../lib/palette";
import { type Slice, toSlices } from "../lib/slices";
import { useAsync } from "../lib/useAsync";
import { haptic } from "../telegram";
import { PeriodPicker } from "./Overview";

export function Categories({
  space,
  onOpenCategory,
}: {
  space: Space;
  onOpenCategory: (categoryId: number) => void;
}) {
  const { client } = useApp();
  const { lang, t } = useI18n();
  const [period, setPeriod] = useState<Period>("month");
  const [kind, setKind] = useState<Kind>("expense");
  const state = useAsync(() => client.summary(space.id, { period }), `${space.id}:${period}`);
  const summary = state.data;

  let body;
  if (state.error !== undefined) body = <ErrorView error={state.error} onRetry={state.reload} />;
  else if (!summary) body = <Loading />;
  else {
    const lines = kind === "expense" ? summary.expenses : summary.incomes;
    const total = kind === "expense" ? summary.expense_minor : summary.income_minor;
    const slices = toSlices(
      lines,
      { uncategorized: t("uncategorized"), other: t("other") },
      lang,
      currentScheme(),
    );
    body =
      slices.length === 0 ? (
        <p className="center muted">{t("empty_list")}</p>
      ) : (
        <Card title={t(kind === "expense" ? "expenses_by_category" : "income_by_category")}>
          <div className="donut" aria-hidden="true">
            <ResponsiveContainer width="100%" height={220}>
              <PieChart>
                <Pie
                  data={slices.map((s) => ({
                    ...s,
                    fill: s.color,
                    value: toChartNumber(s.minor, summary.currency),
                  }))}
                  dataKey="value"
                  nameKey="label"
                  innerRadius="58%"
                  outerRadius="92%"
                  paddingAngle={1}
                  stroke="var(--bg)"
                  strokeWidth={2}
                  isAnimationActive={false}
                />
                <Tooltip
                  contentStyle={{ background: "var(--bg)", border: "1px solid var(--grid)", borderRadius: 8 }}
                  itemStyle={{ color: "var(--text)" }}
                  formatter={(_v, name, item) => [
                    formatMoney((item.payload as Slice).minor, summary.currency, lang),
                    String(name),
                  ]}
                />
              </PieChart>
            </ResponsiveContainer>
            <div className="donut-center">
              <div className="small muted">{t(kind === "expense" ? "expenses" : "income")}</div>
              <div className="strong">{formatMoney(total, summary.currency, lang)}</div>
            </div>
          </div>
          {/* The legend doubles as the table view: label, amount, share — color is never alone. */}
          <table className="legend">
            <thead className="sr-only">
              <tr>
                <th>{t("table_category")}</th>
                <th>{t("table_amount")}</th>
                <th>%</th>
              </tr>
            </thead>
            <tbody>
              {slices.map((s) => {
                const id = s.categoryId;
                const clickable = typeof id === "number";
                return (
                  <tr
                    key={s.key}
                    className={clickable ? "clickable" : ""}
                    onClick={() => {
                      if (typeof id === "number") {
                        haptic.tap();
                        onOpenCategory(id);
                      }
                    }}
                  >
                    <td>
                      <span className="swatch" style={{ background: s.color }} />
                      {s.label}
                    </td>
                    <td className="num">{formatMoney(s.minor, summary.currency, lang)}</td>
                    <td className="num muted">{formatShare(shareTenths(s.minor, total))}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Card>
      );
  }

  const budgets = kind === "expense" ? (summary?.category_budgets ?? []) : [];

  return (
    <>
      <PeriodPicker value={period} onChange={setPeriod} />
      <Segmented
        value={kind}
        onChange={setKind}
        options={[
          { value: "expense", label: t("kind_expense") },
          { value: "income", label: t("kind_income") },
        ]}
      />
      {body}
      {budgets.length > 0 && (
        <Card title={`${t("category_budgets")} · ${t("budget_this_month")}`}>
          {budgets.map((b) => (
            <BudgetBar
              key={b.category.id}
              budget={b}
              label={`${b.category.emoji} ${categoryName(b.category, lang)}`}
            />
          ))}
        </Card>
      )}
    </>
  );
}
