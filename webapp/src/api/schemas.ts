/**
 * Runtime schemas of the API responses (mirror of app/api/schemas.py — keep in sync; the
 * OpenAPI document is at /api/openapi.json). Every response is validated before use, so a
 * backend change shows up as a clear error instead of `undefined` deep in a component.
 */
import { z } from "zod";

/** Integer minor units as a decimal string ("4500000"); never a JSON number. */
export const Minor = z.string().regex(/^-?\d+$/, "minor units must be an integer string");
const Instant = z.iso.datetime({ offset: true });
const Day = z.iso.date();

export const Role = z.enum(["owner", "admin", "member", "viewer"]);
export const SpaceType = z.enum(["personal", "team", "trip", "project"]);
export const Kind = z.enum(["expense", "income"]);
export const Language = z.enum(["uz", "en"]);

export const ErrorBody = z.object({ code: z.string(), message: z.string() });

export const Me = z.object({
  id: z.number().int(),
  first_name: z.string().nullable(),
  username: z.string().nullable(),
  language: Language,
  timezone: z.string(),
  active_space_id: z.number().int().nullable(),
});

export const SpacePermissions = z.object({
  add_record: z.boolean(),
  edit_any_record: z.boolean(),
  manage_members: z.boolean(),
  manage_categories: z.boolean(),
});

export const Space = z.object({
  id: z.number().int(),
  name: z.string(),
  type: SpaceType,
  base_currency: z.string().length(3),
  description: z.string().nullable(),
  role: Role,
  is_active: z.boolean(),
  archived: z.boolean(),
  starts_at: Instant.nullable(),
  ends_at: Instant.nullable(),
  permissions: SpacePermissions,
});

export const Member = z.object({
  user_id: z.number().int(),
  first_name: z.string().nullable(),
  username: z.string().nullable(),
  role: Role,
  joined_at: Instant,
  is_me: z.boolean(),
});

export const SpaceDetail = Space.extend({ members: z.array(Member) });

export const Category = z.object({
  id: z.number().int(),
  name_uz: z.string(),
  name_en: z.string(),
  emoji: z.string(),
  kind: Kind,
  archived: z.boolean(),
});

export const CategoryTotal = z.object({
  category: Category.nullable(),
  total_minor: Minor,
  count: z.number().int(),
});

/** Progress in the current calendar month, whatever period the summary covers. */
export const Budget = z.object({ limit_minor: Minor, spent_minor: Minor, currency: z.string().length(3) });

export const Summary = z.object({
  space_id: z.number().int(),
  currency: z.string().length(3),
  period: z.enum(["today", "week", "month", "custom"]),
  start: Instant,
  end: Instant,
  previous_start: Instant,
  previous_end: Instant,
  expense_minor: Minor,
  income_minor: Minor,
  previous_expense_minor: Minor,
  previous_income_minor: Minor,
  expense_delta_pct: z.string().nullable(),
  income_delta_pct: z.string().nullable(),
  count: z.number().int(),
  pending_fx: z.number().int(),
  expenses: z.array(CategoryTotal),
  incomes: z.array(CategoryTotal),
  daily: z.array(z.object({ date: Day, expense_minor: Minor, income_minor: Minor })),
  top_merchants: z.array(z.object({ merchant: z.string(), total_minor: Minor, count: z.number() })),
  by_member: z.array(
    z.object({
      user_id: z.number().int().nullable(),
      first_name: z.string().nullable(),
      username: z.string().nullable(),
      total_minor: Minor,
      count: z.number().int(),
    }),
  ),
  budget: Budget.nullable(),
  category_budgets: z.array(Budget.extend({ category: Category })),
});

export const Transaction = z.object({
  id: z.number().int(),
  space_id: z.number().int(),
  kind: Kind,
  amount_minor: Minor,
  currency: z.string().length(3),
  base_amount_minor: Minor.nullable(),
  base_currency: z.string().length(3),
  fx_rate: z.string().nullable(),
  fx_date: Day.nullable(),
  fx_stale: z.boolean(),
  category: Category.nullable(),
  merchant: z.string().nullable(),
  note: z.string().nullable(),
  occurred_at: Instant,
  source: z.string(),
  author: z
    .object({ id: z.number().int(), first_name: z.string().nullable(), username: z.string().nullable() })
    .nullable(),
  created_by_me: z.boolean(),
  can_edit: z.boolean(),
  can_delete: z.boolean(),
});

export const TransactionPage = z.object({
  items: z.array(Transaction),
  next_cursor: z.string().nullable(),
});

export type Me = z.infer<typeof Me>;
export type Space = z.infer<typeof Space>;
export type SpaceDetail = z.infer<typeof SpaceDetail>;
export type Member = z.infer<typeof Member>;
export type Category = z.infer<typeof Category>;
export type CategoryTotal = z.infer<typeof CategoryTotal>;
export type Summary = z.infer<typeof Summary>;
export type Transaction = z.infer<typeof Transaction>;
export type TransactionPage = z.infer<typeof TransactionPage>;
export type Kind = z.infer<typeof Kind>;
export type Role = z.infer<typeof Role>;
export type SpaceType = z.infer<typeof SpaceType>;
export type Budget = z.infer<typeof Budget>;
