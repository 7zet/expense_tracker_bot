import { describe, expect, it } from "vitest";

import { budgetLevel, budgetTenths } from "./budget";

const share = (spent: string, limit: string) => budgetTenths({ spent_minor: spent, limit_minor: limit });

describe("budget progress", () => {
  it("computes the share with big integers", () => {
    expect(share("0", "100000")).toBe(0);
    expect(share("85000", "100000")).toBe(850);
    expect(share("150000", "100000")).toBe(1500);
  });

  it("does not round up to 100% before the limit is reached", () => {
    expect(share("99999", "100000")).toBe(999);
    expect(share("100000", "100000")).toBe(1000);
  });

  it("uses the bot's warning thresholds", () => {
    expect([799, 800, 999, 1000].map(budgetLevel)).toEqual(["ok", "warn", "warn", "bad"]);
  });
});
