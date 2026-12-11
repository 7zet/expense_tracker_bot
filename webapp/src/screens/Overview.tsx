import { lazy, Suspense, useState } from "react";

import type { Period } from "../api/client";
import type { Space, Summary } from "../api/schemas";
import { Card, ErrorView, Loading, Segmented } from "../components/common";
import { useApp } from "../context";
import { type MessageKey, useI18n } from "../i18n";
import { personName } from "../lib/labels";
import { formatMoney, formatShare, shareTenths } from "../lib/money";
import { useAsync } from "../lib/useAsync";

// Recharts is loaded on demand: the numbers show up before the chart code arrives.
const TrendChart = lazy(() => import("../components/TrendChart"));

const VS_KEY: Readonly<Record<Summary["period"], MessageKey>> = {
  today: "vs_today",
  week: "vs_week",
  month: "vs_month",
  custom: "vs_custom",
};

export function PeriodPicker({ value, onChange }: { value: Period; onChange: (p: Period) => void }) {
  const { t } = useI18n();
  return (
    <Segmented
      value={value}
      onChange={onChange}
      options={[
        { value: "today", label: t("period_today") },
        { value: "week", label: t("period_week") },
        { value: "month", label: t("period_month") },
      ]}
    />
  );
}

function Delta({ pct, label, inverse }: { pct: string | null; label: string; inverse?: boolean }) {
  if (pct === null) return null;
  const up = pct.startsWith("+") && pct !== "+0.0" && pct !== "+0";
  const down = pct.startsWith("-");
  const arrow = up ? "▲" : down ? "▼" : "=";
  // For expenses "up" is bad; the arrow + sign carry the meaning, color only reinforces it.
  const tone = up !== (inverse === true) ? "bad" : down !== (inverse === true) ? "good" : "";
  return (
    <div className="delta">
      <span className={tone}>
        {arrow} {pct.replace("-", "−")}%
      </span>{" "}
      <span className="muted">{label}</span>
    </div>
  );
}

export function Overview({ space }: { space: Space }) {
  const { client } = useApp();
  const [period, setPeriod] = useState<Period>("month");
  const state = useAsync(() => client.summary(space.id, { period }), `${space.id}:${period}`);

  return (
    <>
      <PeriodPicker value={period} onChange={setPeriod} />
      {state.error !== undefined ? (
        <ErrorView error={state.error} onRetry={state.reload} />
      ) : !state.data ? (
        <Loading />
      ) : (
        <OverviewBody summary={state.data} />
      )}
    </>
  );
}

function OverviewBody({ summary }: { summary: Summary }) {
  const { lang, t } = useI18n();
  const ccy = summary.currency;
  return (
    <>
      <Card>
        <div className="label">{t("expenses")}</div>
        <div className="hero">{formatMoney(summary.expense_minor, ccy, lang)}</div>
        <Delta pct={summary.expense_delta_pct} label={t(VS_KEY[summary.period])} />
        <div className="row-between top-gap">
          <span className="muted">{t("income")}</span>
          <span className="income">{formatMoney(summary.income_minor, ccy, lang, { signed: true })}</span>
        </div>
        <div className="muted small">{t("records_count", { n: summary.count })}</div>
        {summary.pending_fx > 0 && (
          <p className="notice">⏳ {t("pending_fx", { n: summary.pending_fx })}</p>
        )}
      </Card>

      {summary.budget && (
        <Card title={t("budget_title")}>
          <BudgetBar budget={summary.budget} />
        </Card>
      )}

      {summary.count === 0 ? (
        <p className="center muted">{t("no_records")}</p>
      ) : (
        <>
          {summary.daily.length > 1 && (
            <Suspense fallback={<div className="card chart-placeholder" />}>
              <TrendChart summary={summary} />
            </Suspense>
          )}
          {summary.top_merchants.length > 0 && (
            <Card title={t("top_merchants")}>
              {summary.top_merchants.map((m) => (
                <div className="row-between line" key={m.merchant}>
                  <span>{m.merchant}</span>
                  <span>{formatMoney(m.total_minor, ccy, lang)}</span>
                </div>
              ))}
            </Card>
          )}
          {summary.by_member.length > 0 && (
            <Card title={t("by_member")}>
              {summary.by_member.map((m) => (
                <div className="row-between line" key={m.user_id ?? "gone"}>
                  <span>{personName(m)}</span>
                  <span>{formatMoney(m.total_minor, ccy, lang)}</span>
                </div>
              ))}
            </Card>
          )}
        </>
      )}
    </>
  );
}

function BudgetBar({ budget }: { budget: NonNullable<Summary["budget"]> }) {
  const { lang, t } = useI18n();
  const tenths = shareTenths(budget.spent_minor, budget.limit_minor);
  const level = tenths >= 1000 ? "bad" : tenths >= 800 ? "warn" : "ok";
  return (
    <>
      <div
        className="progress"
        role="progressbar"
        aria-valuenow={Math.min(tenths / 10, 100)}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        <div className={`progress-fill ${level}`} style={{ width: `${Math.min(tenths / 10, 100)}%` }} />
      </div>
      <div className="row-between small top-gap">
        <span>
          {t("budget_of", {
            spent: formatMoney(budget.spent_minor, budget.currency, lang),
            limit: formatMoney(budget.limit_minor, budget.currency, lang),
          })}
        </span>
        <span>{formatShare(tenths)}</span>
      </div>
    </>
  );
}
