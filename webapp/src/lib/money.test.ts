import { describe, expect, it } from "vitest";

import {
  formatAmount,
  formatCompact,
  formatMoney,
  formatShare,
  minorUnits,
  parseMinor,
  shareTenths,
  sumMinor,
  toChartNumber,
} from "./money";

const NB = " ";

describe("formatMoney", () => {
  it("formats UZS without zero tiyin, with so'm in Uzbek and the code in English", () => {
    expect(formatMoney("4500000", "UZS", "uz")).toBe(`45${NB}000 so'm`);
    expect(formatMoney("4500000", "UZS", "en")).toBe(`45${NB}000 UZS`);
  });

  it("keeps a non-zero fraction at the currency's precision", () => {
    expect(formatMoney("350", "USD", "en")).toBe("3.50 USD");
    expect(formatMoney("305", "USD", "en")).toBe("3.05 USD");
    expect(formatMoney("300", "USD", "uz")).toBe("3 USD");
    expect(formatMoney("123456789", "UZS", "uz")).toBe(`1${NB}234${NB}567.89 so'm`);
  });

  it("handles zero-exponent currencies", () => {
    expect(minorUnits("JPY")).toBe(0);
    expect(formatMoney("1200", "JPY", "en")).toBe(`1${NB}200 JPY`);
  });

  it("is exact beyond the float range", () => {
    // 2^63 - 1 minor units: a double would round this.
    expect(formatMoney("9223372036854775807", "UZS", "en")).toBe(
      `92${NB}233${NB}720${NB}368${NB}547${NB}758.07 UZS`,
    );
  });

  it("signs and negatives", () => {
    expect(formatMoney("100000", "UZS", "en", { signed: true })).toBe(`+1${NB}000 UZS`);
    expect(formatMoney("-250", "USD", "en")).toBe("−2.50 USD");
    expect(formatMoney("0", "UZS", "en", { signed: true })).toBe("0 UZS");
  });

  it("unknown currencies default to two decimals", () => {
    expect(formatMoney("1999", "XYZ", "en")).toBe("19.99 XYZ");
  });

  it("rejects anything that isn't an integer string", () => {
    for (const bad of ["1.5", "1e3", "", " 1", "abc", "0x10"]) {
      expect(() => parseMinor(bad)).toThrow();
    }
  });

  it("formatAmount has no currency label", () => {
    expect(formatAmount(12345n)).toBe("123.45");
  });
});

describe("compact, shares, sums", () => {
  it("formats axis labels", () => {
    expect(formatCompact("125000000", "UZS", "en")).toBe("1.3M");
    expect(formatCompact("125000000", "UZS", "uz")).toBe("1,3 mln");
    expect(formatCompact("4500000", "UZS", "en")).toBe("45K");
    expect(formatCompact("50000", "UZS", "en")).toBe("500");
    expect(formatCompact("300000000000", "UZS", "uz")).toBe("3 mlrd");
  });

  it("computes shares in tenths of a percent, half-up", () => {
    expect(shareTenths("1", "8")).toBe(125);
    expect(formatShare(125)).toBe("12.5%");
    expect(formatShare(1000)).toBe("100%");
    expect(shareTenths("5", "0")).toBe(0);
  });

  it("sums exactly and converts to chart numbers", () => {
    expect(sumMinor(["9007199254740993", "1"]).toString()).toBe("9007199254740994");
    expect(toChartNumber("4500000", "UZS")).toBe(45000);
  });
});
