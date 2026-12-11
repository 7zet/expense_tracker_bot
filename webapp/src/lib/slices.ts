import type { CategoryTotal } from "../api/schemas";
import type { Lang } from "../i18n";
import { categoryName } from "./labels";
import { sumMinor } from "./money";
import { CATEGORICAL, MAX_SLICES, OTHER_COLOR } from "./palette";

export interface Slice {
  key: string;
  label: string;
  minor: string;
  count: number;
  color: string;
  categoryId: number | null | "other";
}

/** Top categories keep a fixed slot order (1..7); the rest fold into "Other". */
export function toSlices(
  lines: readonly CategoryTotal[],
  labels: { uncategorized: string; other: string },
  lang: Lang,
  scheme: "light" | "dark",
): Slice[] {
  const colors = CATEGORICAL[scheme];
  const head = lines.length > MAX_SLICES + 1 ? lines.slice(0, MAX_SLICES) : lines;
  const tail = lines.slice(head.length);
  const slices: Slice[] = head.map((line, i) => ({
    key: String(line.category?.id ?? "none"),
    label: line.category
      ? `${line.category.emoji} ${categoryName(line.category, lang)}`
      : labels.uncategorized,
    minor: line.total_minor,
    count: line.count,
    color: colors[i % colors.length] ?? OTHER_COLOR[scheme],
    categoryId: line.category?.id ?? null,
  }));
  if (tail.length > 0) {
    slices.push({
      key: "other",
      label: labels.other,
      minor: sumMinor(tail.map((l) => l.total_minor)).toString(),
      count: tail.reduce((n, l) => n + l.count, 0),
      color: OTHER_COLOR[scheme],
      categoryId: "other",
    });
  }
  return slices;
}
