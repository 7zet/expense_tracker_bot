import type { Budget } from "../api/schemas";
import { parseMinor, shareTenths } from "./money";

export type BudgetLevel = "ok" | "warn" | "bad";

/** Share of the limit used, in tenths of a percent. Rounding never hides a crossed limit, nor
 * shows 100% before it is reached. */
export function budgetTenths(budget: Pick<Budget, "spent_minor" | "limit_minor">): number {
  const tenths = shareTenths(budget.spent_minor, budget.limit_minor);
  const reached = parseMinor(budget.spent_minor) >= parseMinor(budget.limit_minor);
  return reached ? tenths : Math.min(tenths, 999);
}

/** Same thresholds as the bot's warnings: 80% and 100%. */
export function budgetLevel(tenths: number): BudgetLevel {
  return tenths >= 1000 ? "bad" : tenths >= 800 ? "warn" : "ok";
}
