import { describe, expect, it } from 'vitest'
import {
  addDays, addMonths, compactMoney, daysBetween, dueText, longDate, money, monthEnd, monthGrid, parseMoney,
  percentChange, shortDate, weekStart,
} from './format'

const plain = (text: string) => text.replaceAll(' ', ' ')

describe('pul', () => {
  it('guruhlab yozadi', () => {
    expect(plain(money(1_500_000))).toBe("1 500 000 so'm")
    expect(plain(money(0))).toBe("0 so'm")
    expect(plain(money(-780_000))).toBe("−780 000 so'm")
    expect(plain(money(999))).toBe("999 so'm")
  })
  it('qisqartiradi', () => {
    expect([4_500_000, 180_000, 999_950, 1_000_000_000, 950, -2_000_000].map((v) => plain(compactMoney(v)))).toEqual([
      '4,5 mln', '180 ming', '1 mln', '1 mlrd', '950', '−2 mln',
    ])
  })
  it("kiritilgan matnni o'qiydi", () => {
    expect(parseMoney("1 500 000 so'm")).toBe(1_500_000)
    expect(parseMoney('')).toBeNull()
    expect(parseMoney('abc')).toBeNull()
  })
  it('foizda solishtiradi', () => {
    expect(percentChange(150, 100)).toBe(50)
    expect(percentChange(-50, -100)).toBe(50)
    expect(percentChange(5, 0)).toBeNull()
  })
})

describe('sana', () => {
  it("o'zbekcha yozadi", () => {
    expect(longDate('2026-12-20')).toBe('20-dekabr, yakshanba')
    expect(shortDate('2025-01-05', '2026-12-12')).toBe('5-yanvar 2025')
    expect(shortDate('2026-01-05', '2026-12-12')).toBe('5-yanvar')
  })
  it('hisoblaydi', () => {
    expect(addDays('2026-12-31', 1)).toBe('2027-01-01')
    expect(addDays('2028-03-01', -1)).toBe('2028-02-29')
    expect(daysBetween('2026-12-12', '2026-12-10')).toBe(-2)
    expect(addMonths('2026-01-31', 1)).toBe('2026-02-01')
    expect(addMonths('2026-01-15', -1)).toBe('2025-12-01')
    expect(monthEnd('2026-02-10')).toBe('2026-02-28')
    expect(weekStart('2026-12-13')).toBe('2026-12-07')
  })
  it("oy to'rini to'liq haftalardan yig'adi", () => {
    const grid = monthGrid('2026-12-12')
    expect(grid.length % 7).toBe(0)
    expect([grid[0], grid.at(-1)]).toEqual(['2026-11-30', '2027-01-03'])
  })
  it('muddatni aytadi', () => {
    expect([-2, 0, 1, 3].map(dueText)).toEqual(["2 kun o'tib ketdi", 'bugun', 'ertaga', '3 kun qoldi'])
  })
})
