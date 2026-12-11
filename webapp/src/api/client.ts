/**
 * Hand-written, typed API client: every response is validated with zod (api/schemas.ts).
 * Auth: `Authorization: tma <initData>` on every request (CLAUDE.md §8).
 */
import { z } from "zod";

import * as s from "./schemas";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

export type Period = "today" | "week" | "month";

export interface TransactionFilters {
  spaceId?: number;
  categoryId?: number;
  memberId?: number;
  kind?: s.Kind;
  dateFrom?: string;
  dateTo?: string;
}

export interface TransactionPatch {
  space_id?: number;
  category_id?: number;
  note?: string | null;
}

export interface ClientOptions {
  initData: string;
  baseUrl?: string;
  fetch?: typeof fetch;
}

type Query = Record<string, string | number | boolean | undefined>;

function queryString(query: Query): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  const text = params.toString();
  return text ? `?${text}` : "";
}

export function createClient(options: ClientOptions) {
  const base = options.baseUrl ?? "/api";
  const doFetch = options.fetch ?? window.fetch.bind(window);

  async function request<T>(
    schema: z.ZodType<T> | null,
    path: string,
    init: { method?: string; query?: Query; body?: unknown } = {},
  ): Promise<T> {
    const headers: Record<string, string> = { Authorization: `tma ${options.initData}` };
    if (init.body !== undefined) headers["Content-Type"] = "application/json";
    let response: Response;
    try {
      response = await doFetch(`${base}${path}${queryString(init.query ?? {})}`, {
        method: init.method ?? "GET",
        headers,
        ...(init.body !== undefined ? { body: JSON.stringify(init.body) } : {}),
      });
    } catch {
      throw new ApiError(0, "network", "network error");
    }
    if (!response.ok) {
      const parsed = s.ErrorBody.safeParse(await response.json().catch(() => null));
      throw parsed.success
        ? new ApiError(response.status, parsed.data.code, parsed.data.message)
        : new ApiError(response.status, `http_${response.status}`, response.statusText);
    }
    if (schema === null) return undefined as T;
    const result = schema.safeParse(await response.json().catch(() => undefined));
    if (!result.success) {
      throw new ApiError(response.status, "bad_response", z.prettifyError(result.error));
    }
    return result.data;
  }

  return {
    me: () => request(s.Me, "/me"),
    spaces: (includeArchived = false) =>
      request(z.array(s.Space), "/spaces", { query: { include_archived: includeArchived } }),
    space: (id: number) => request(s.SpaceDetail, `/spaces/${id}`),
    categories: (id: number) => request(z.array(s.Category), `/spaces/${id}/categories`),
    summary: (id: number, range: { period: Period } | { dateFrom: string; dateTo: string }) =>
      request(s.Summary, `/spaces/${id}/summary`, {
        query:
          "period" in range
            ? { period: range.period }
            : { date_from: range.dateFrom, date_to: range.dateTo },
      }),
    transactions: (filters: TransactionFilters, cursor?: string, limit = 30) =>
      request(s.TransactionPage, "/transactions", {
        query: {
          space_id: filters.spaceId,
          category_id: filters.categoryId,
          member_id: filters.memberId,
          kind: filters.kind,
          date_from: filters.dateFrom,
          date_to: filters.dateTo,
          cursor,
          limit,
        },
      }),
    patchTransaction: (id: number, patch: TransactionPatch) =>
      request(s.Transaction, `/transactions/${id}`, { method: "PATCH", body: patch }),
    deleteTransaction: (id: number) =>
      request(null, `/transactions/${id}`, { method: "DELETE" }),
  };
}

export type ApiClient = ReturnType<typeof createClient>;
