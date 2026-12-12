import type { Budget } from "../api/schemas";
import { useI18n } from "../i18n";
import { budgetLevel, budgetTenths } from "../lib/budget";
import { formatMoney, formatShare } from "../lib/money";

/** Progress bar of one monthly budget; the numbers and share are always written out too. */
export function BudgetBar({ budget, label }: { budget: Budget; label: string }) {
  const { lang, t } = useI18n();
  const tenths = budgetTenths(budget);
  const width = Math.min(tenths / 10, 100);
  return (
    <div className="budget">
      <div className="row-between small">
        <span>{label}</span>
        <span>{formatShare(tenths)}</span>
      </div>
      <div
        className="progress top-gap"
        role="progressbar"
        aria-label={label}
        aria-valuenow={width}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        <div className={`progress-fill ${budgetLevel(tenths)}`} style={{ width: `${width}%` }} />
      </div>
      <div className="small muted">
        {t("budget_of", {
          spent: formatMoney(budget.spent_minor, budget.currency, lang),
          limit: formatMoney(budget.limit_minor, budget.currency, lang),
        })}
      </div>
    </div>
  );
}
