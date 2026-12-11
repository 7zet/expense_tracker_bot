/**
 * Dates. The API sends instants (ISO 8601 with offset) and local days ("YYYY-MM-DD");
 * instants are shown in the user's time zone from /api/me (default Asia/Tashkent), never in
 * the phone's zone, so the dashboard agrees with the bot.
 */
import type { Lang } from "../i18n";

const MONTHS: Readonly<Record<Lang, readonly string[]>> = {
  en: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
  uz: ["yan", "fev", "mar", "apr", "may", "iyn", "iyl", "avg", "sen", "okt", "noy", "dek"],
};

export interface ZonedParts {
  year: number;
  month: number; // 1..12
  day: number;
  hour: number;
  minute: number;
}

const formatters = new Map<string, Intl.DateTimeFormat>();

function formatterFor(timeZone: string): Intl.DateTimeFormat {
  let f = formatters.get(timeZone);
  if (!f) {
    f = new Intl.DateTimeFormat("en-GB", {
      timeZone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    });
    formatters.set(timeZone, f);
  }
  return f;
}

export function zonedParts(instant: string | Date, timeZone: string): ZonedParts {
  const date = typeof instant === "string" ? new Date(instant) : instant;
  if (Number.isNaN(date.getTime())) throw new Error(`invalid date: ${String(instant)}`);
  const parts: Record<string, number> = {};
  for (const p of formatterFor(timeZone).formatToParts(date)) {
    if (p.type !== "literal") parts[p.type] = Number(p.value);
  }
  return {
    year: parts.year ?? 0,
    month: parts.month ?? 0,
    day: parts.day ?? 0,
    hour: parts.hour ?? 0,
    minute: parts.minute ?? 0,
  };
}

const pad = (n: number): string => String(n).padStart(2, "0");

/** Local calendar day of an instant: "2026-12-11". */
export function localDay(instant: string | Date, timeZone: string): string {
  const p = zonedParts(instant, timeZone);
  return `${p.year}-${pad(p.month)}-${pad(p.day)}`;
}

export function formatTime(instant: string, timeZone: string): string {
  const p = zonedParts(instant, timeZone);
  return `${pad(p.hour)}:${pad(p.minute)}`;
}

function splitDay(day: string): [number, number, number] {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day);
  if (!m) throw new Error(`not a day: ${day}`);
  return [Number(m[1]), Number(m[2]), Number(m[3])];
}

/** "2026-12-11" ± n days (calendar arithmetic in UTC, so no DST surprises). */
export function addDays(day: string, n: number): string {
  const [y, m, d] = splitDay(day);
  const date = new Date(Date.UTC(y, m - 1, d + n));
  return `${date.getUTCFullYear()}-${pad(date.getUTCMonth() + 1)}-${pad(date.getUTCDate())}`;
}

/** "11 Dec" / "11-dek"; the year is added when it differs from `currentYear`. */
export function formatDay(day: string, lang: Lang, currentYear?: number): string {
  const [y, m, d] = splitDay(day);
  const month = MONTHS[lang][m - 1] ?? "";
  const base = lang === "uz" ? `${d}-${month}` : `${d} ${month}`;
  return currentYear === undefined || currentYear === y ? base : `${base} ${y}`;
}

export interface RelativeLabels {
  today: string;
  yesterday: string;
}

/** Day header in lists: "Today" / "Yesterday" / "9 Dec" / "9 Dec 2025". */
export function formatDayHeader(
  day: string,
  today: string,
  lang: Lang,
  labels: RelativeLabels,
): string {
  if (day === today) return labels.today;
  if (day === addDays(today, -1)) return labels.yesterday;
  return formatDay(day, lang, splitDay(today)[0]);
}

/** "1–11 Dec" style span for an inclusive range of local days. */
export function formatSpan(first: string, last: string, lang: Lang): string {
  if (first === last) return formatDay(first, lang);
  return `${formatDay(first, lang)} – ${formatDay(last, lang)}`;
}
