import { describe, expect, it } from "vitest";

import type { CategoryTotal } from "../api/schemas";
import { CATEGORICAL, OTHER_COLOR } from "./palette";
import { toSlices } from "./slices";

const line = (id: number | null, total: string): CategoryTotal => ({
  category:
    id === null
      ? null
      : { id, name_uz: `uz${id}`, name_en: `en${id}`, emoji: "•", kind: "expense", archived: false },
  total_minor: total,
  count: 1,
});

const labels = { uncategorized: "No category", other: "Other" };

describe("toSlices", () => {
  it("assigns palette slots in fixed order", () => {
    const slices = toSlices([line(1, "300"), line(null, "200")], labels, "en", "light");
    expect(slices.map((s) => s.label)).toEqual(["• en1", "No category"]);
    expect(slices.map((s) => s.color)).toEqual(CATEGORICAL.light.slice(0, 2));
  });

  it("folds everything after the 7th slice into Other with an exact sum", () => {
    const lines = Array.from({ length: 10 }, (_, i) => line(i + 1, String(100 - i)));
    const slices = toSlices(lines, labels, "uz", "dark");
    expect(slices).toHaveLength(8);
    const other = slices[7];
    expect(other?.label).toBe("Other");
    expect(other?.minor).toBe(String(93 + 92 + 91));
    expect(other?.color).toBe(OTHER_COLOR.dark);
  });

  it("keeps 8 categories without an Other slice", () => {
    const lines = Array.from({ length: 8 }, (_, i) => line(i + 1, "10"));
    expect(toSlices(lines, labels, "en", "light").some((s) => s.key === "other")).toBe(false);
  });
});
