/**
 * Money formatting. The API sends amounts as integer minor units in a *string*
 * ("4500000" = 45 000.00 UZS); arithmetic here uses BigInt, never floats.
 * Mirrors app/domain/money.py (ISO 4217 exponents) and app/bot/formatting.py (display).
 */
import type { Lang } from "../i18n";

export const MINOR_UNITS: Readonly<Record<string, number>> = {
  UZS: 2,
  USD: 2,
  EUR: 2,
  RUB: 2,
  KZT: 2,
  GBP: 2,
  CNY: 2,
  TRY: 2,
  CHF: 2,
  AED: 2,
  KGS: 2,
  TJS: 2,
  JPY: 0,
  KRW: 0,
};

const MINOR_RE = /^-?\d+$/;
// Non-breaking space: "45 000" never wraps between groups.
const GROUP = " ";

export function minorUnits(currency: string): number {
  return MINOR_UNITS[currency.toUpperCase()] ?? 2;
}

export function parseMinor(amountMinor: string): bigint {
  if (!MINOR_RE.test(amountMinor)) throw new Error(`not a minor amount: ${amountMinor}`);
  return BigInt(amountMinor);
}

function group(digits: string): string {
  return digits.replace(/\B(?=(\d{3})+(?!\d))/g, GROUP);
}

/** "so'm" after UZS in Uzbek, the ISO code otherwise (like the bot). */
export function currencyLabel(currency: string, lang: Lang): string {
  return currency === "UZS" && lang === "uz" ? "so'm" : currency;
}

/** 4500000 UZS → "45 000"; 350 USD → "3.50"; fraction only when it isn't zero. */
export function formatAmount(amountMinor: string | bigint): string {
  return formatNumber(typeof amountMinor === "bigint" ? amountMinor : parseMinor(amountMinor), 2);
}

function formatNumber(value: bigint, exponent: number): string {
  const negative = value < 0n;
  const abs = negative ? -value : value;
  const scale = 10n ** BigInt(exponent);
  const integer = abs / scale;
  const fraction = abs % scale;
  let text = group(integer.toString());
  if (exponent > 0 && fraction !== 0n) {
    text += "." + fraction.toString().padStart(exponent, "0");
  }
  return (negative ? "−" : "") + text;
}

export interface FormatOptions {
  /** Prefix "+" for positive amounts (income lines). */
  signed?: boolean;
}

/** "45 000 so'm", "3.50 USD", "1 200 JPY". */
export function formatMoney(
  amountMinor: string | bigint,
  currency: string,
  lang: Lang,
  options: FormatOptions = {},
): string {
  const value = typeof amountMinor === "bigint" ? amountMinor : parseMinor(amountMinor);
  const text = formatNumber(value, minorUnits(currency));
  const sign = options.signed === true && value > 0n ? "+" : "";
  return `${sign}${text} ${currencyLabel(currency, lang)}`;
}

/** Short label for chart axes: 1 250 000 so'm → "1.3M" / "1,3 mln". */
export function formatCompact(amountMinor: string | bigint, currency: string, lang: Lang): string {
  const value = typeof amountMinor === "bigint" ? amountMinor : parseMinor(amountMinor);
  const major = value / 10n ** BigInt(minorUnits(currency));
  const abs = major < 0n ? -major : major;
  const units: [bigint, string, string][] = [
    [1_000_000_000n, "B", "mlrd"],
    [1_000_000n, "M", "mln"],
    [1_000n, "K", "ming"],
  ];
  for (const [size, en, uz] of units) {
    if (abs >= size) {
      // One decimal, rounded half-up, computed in integers.
      const tenths = (abs * 10n + size / 2n) / size;
      const whole = tenths / 10n;
      const rest = tenths % 10n;
      const number = rest === 0n ? whole.toString() : `${whole}${lang === "uz" ? "," : "."}${rest}`;
      const sign = major < 0n ? "−" : "";
      return lang === "uz" ? `${sign}${number} ${uz}` : `${sign}${number}${en}`;
    }
  }
  return formatNumber(major, 0);
}

/** Share of `part` in `total` in tenths of a percent, rounded half-up (12.5% → 125). */
export function shareTenths(part: string | bigint, total: string | bigint): number {
  const p = typeof part === "bigint" ? part : parseMinor(part);
  const t = typeof total === "bigint" ? total : parseMinor(total);
  if (t <= 0n) return 0;
  return Number((p * 1000n + t / 2n) / t);
}

export function formatShare(tenths: number): string {
  return `${Math.trunc(tenths / 10)}${tenths % 10 === 0 ? "" : `.${tenths % 10}`}%`;
}

/**
 * Chart geometry only (bar heights, donut angles). Labels always come from the exact strings
 * above; a double is fine for pixels.
 */
export function toChartNumber(amountMinor: string, currency: string): number {
  return Number(parseMinor(amountMinor)) / 10 ** minorUnits(currency);
}

export function sumMinor(values: readonly string[]): bigint {
  return values.reduce((acc, v) => acc + parseMinor(v), 0n);
}
