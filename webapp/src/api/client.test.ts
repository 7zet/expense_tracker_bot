import { describe, expect, it, vi } from "vitest";

import { ApiError, createClient } from "./client";

const me = {
  id: 7,
  first_name: "Ali",
  username: null,
  language: "uz",
  timezone: "Asia/Tashkent",
  active_space_id: 3,
};

const tx = {
  id: 1,
  space_id: 3,
  kind: "expense",
  amount_minor: "4500000",
  currency: "UZS",
  base_amount_minor: "4500000",
  base_currency: "UZS",
  fx_rate: "1",
  fx_date: "2026-12-11",
  fx_stale: false,
  category: { id: 5, name_uz: "Transport", name_en: "Transport", emoji: "🚕", kind: "expense", archived: false },
  merchant: "Taksi",
  note: null,
  occurred_at: "2026-12-11T08:20:00Z",
  source: "text",
  author: null,
  created_by_me: true,
  can_edit: true,
  can_delete: true,
};

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function clientWith(response: Response | (() => never)) {
  const fetchMock = vi.fn((_url: string, _init?: RequestInit) =>
    typeof response === "function" ? Promise.reject(new TypeError("offline")) : Promise.resolve(response),
  );
  const client = createClient({ initData: "query_id=1&hash=abc", fetch: fetchMock as unknown as typeof fetch });
  return { client, fetchMock };
}

describe("api client", () => {
  it("sends initData in the Authorization header and validates the response", async () => {
    const { client, fetchMock } = clientWith(json(me));
    await expect(client.me()).resolves.toEqual(me);
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe("/api/me");
    expect((init?.headers as Record<string, string>).Authorization).toBe("tma query_id=1&hash=abc");
  });

  it("builds query strings without empty filters", async () => {
    const { client, fetchMock } = clientWith(json({ items: [tx], next_cursor: "abc" }));
    const page = await client.transactions({ spaceId: 3, kind: "expense" }, "cur");
    expect(page.items[0]?.amount_minor).toBe("4500000");
    expect(fetchMock.mock.calls[0]?.[0]).toBe(
      "/api/transactions?space_id=3&kind=expense&cursor=cur&limit=30",
    );
  });

  it("rejects money sent as a JSON number", async () => {
    const { client } = clientWith(json({ items: [{ ...tx, amount_minor: 4500000 }], next_cursor: null }));
    await expect(client.transactions({})).rejects.toMatchObject({ code: "bad_response" });
  });

  it("rejects decimal strings and unknown enum values", async () => {
    const decimal = clientWith(json({ items: [{ ...tx, amount_minor: "45000.00" }], next_cursor: null }));
    await expect(decimal.client.transactions({})).rejects.toBeInstanceOf(ApiError);
    const role = clientWith(json({ ...me, language: "ru" }));
    await expect(role.client.me()).rejects.toMatchObject({ code: "bad_response" });
  });

  it("maps error bodies to ApiError codes", async () => {
    const { client } = clientWith(json({ code: "init_data_expired", message: "expired" }, 401));
    await expect(client.me()).rejects.toMatchObject({ status: 401, code: "init_data_expired" });
  });

  it("handles non-JSON errors and network failures", async () => {
    const html = clientWith(new Response("<html>bad gateway</html>", { status: 502 }));
    await expect(html.client.me()).rejects.toMatchObject({ status: 502, code: "http_502" });
    const offline = clientWith(() => {
      throw new Error("unused");
    });
    await expect(offline.client.me()).rejects.toMatchObject({ code: "network" });
  });

  it("sends PATCH bodies as JSON and accepts 204 on delete", async () => {
    const patch = clientWith(json(tx));
    await patch.client.patchTransaction(1, { note: null, category_id: 5 });
    const init = patch.fetchMock.mock.calls[0]?.[1];
    expect(init?.method).toBe("PATCH");
    expect(init?.body).toBe(JSON.stringify({ note: null, category_id: 5 }));

    const del = clientWith(new Response(null, { status: 204 }));
    await expect(del.client.deleteTransaction(1)).resolves.toBeUndefined();
    expect(del.fetchMock.mock.calls[0]?.[1]?.method).toBe("DELETE");
  });
});
