import { describe, expect, it } from "vitest";

import { addDays, formatDay, formatDayHeader, formatSpan, formatTime, localDay } from "./dates";

const TZ = "Asia/Tashkent"; // UTC+5, no DST
const labels = { today: "Today", yesterday: "Yesterday" };

describe("dates", () => {
  it("shows instants in the user's time zone, not the device's", () => {
    // 20:30 UTC on 10 Dec is already 11 Dec 01:30 in Tashkent.
    expect(localDay("2026-12-10T20:30:00Z", TZ)).toBe("2026-12-11");
    expect(formatTime("2026-12-10T20:30:00Z", TZ)).toBe("01:30");
    expect(localDay("2026-12-10T20:30:00Z", "UTC")).toBe("2026-12-10");
    expect(formatTime("2026-12-11T13:20:00+05:00", TZ)).toBe("13:20");
  });

  it("adds days across month and year ends", () => {
    expect(addDays("2026-12-31", 1)).toBe("2027-01-01");
    expect(addDays("2026-03-01", -1)).toBe("2026-02-28");
    expect(addDays("2028-03-01", -1)).toBe("2028-02-29");
  });

  it("formats days per language", () => {
    expect(formatDay("2026-12-11", "en")).toBe("11 Dec");
    expect(formatDay("2026-12-11", "uz")).toBe("11-dek");
    expect(formatDay("2025-01-05", "en", 2026)).toBe("5 Jan 2025");
    expect(formatDay("2026-01-05", "en", 2026)).toBe("5 Jan");
    expect(formatSpan("2026-12-01", "2026-12-11", "en")).toBe("1 Dec – 11 Dec");
    expect(formatSpan("2026-12-11", "2026-12-11", "uz")).toBe("11-dek");
  });

  it("labels today and yesterday", () => {
    expect(formatDayHeader("2026-12-11", "2026-12-11", "en", labels)).toBe("Today");
    expect(formatDayHeader("2026-12-10", "2026-12-11", "en", labels)).toBe("Yesterday");
    expect(formatDayHeader("2026-12-01", "2026-12-11", "uz", labels)).toBe("1-dek");
    expect(formatDayHeader("2025-12-31", "2026-01-02", "en", labels)).toBe("31 Dec 2025");
  });

  it("rejects malformed input", () => {
    expect(() => formatDay("11.12.2026", "en")).toThrow();
    expect(() => localDay("nope", TZ)).toThrow();
  });
});
