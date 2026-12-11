import { useCallback, useEffect, useRef, useState } from "react";

import type { TransactionFilters } from "../api/client";
import type { Category, Kind, Member, Space, Transaction } from "../api/schemas";
import { ErrorView, Loading } from "../components/common";
import { TransactionSheet } from "../components/TransactionSheet";
import { useApp } from "../context";
import { useI18n } from "../i18n";
import { formatDayHeader, formatTime, localDay } from "../lib/dates";
import { categoryName, personName } from "../lib/labels";
import { formatMoney } from "../lib/money";
import { useAsync } from "../lib/useAsync";
import { haptic } from "../telegram";

interface ListState {
  items: Transaction[];
  cursor: string | null;
  loading: boolean;
  error: unknown;
}

const EMPTY: ListState = { items: [], cursor: null, loading: true, error: undefined };

export function Transactions({
  space,
  initialCategoryId,
}: {
  space: Space;
  initialCategoryId?: number;
}) {
  const { client, today } = useApp();
  const { lang, t } = useI18n();
  const [filters, setFilters] = useState<TransactionFilters>({
    spaceId: space.id,
    ...(initialCategoryId !== undefined ? { categoryId: initialCategoryId } : {}),
  });

  const meta = useAsync(
    () => Promise.all([client.categories(space.id), client.space(space.id)]),
    `meta:${space.id}`,
  );
  const categories: Category[] = meta.data?.[0] ?? [];
  const members: Member[] = meta.data?.[1].members ?? [];

  type FilterPatch = { [K in keyof TransactionFilters]?: TransactionFilters[K] | undefined };
  const update = (patch: FilterPatch): void => {
    haptic.select();
    setFilters((f) => {
      const merged: FilterPatch = { ...f, ...patch };
      const next: Record<string, unknown> = {};
      for (const [k, v] of Object.entries(merged)) if (v !== undefined && v !== "") next[k] = v;
      return next;
    });
  };

  const shared = space.type !== "personal";
  const hasFilters = Object.keys(filters).length > 1;

  return (
    <>
      <div className="filters">
        <select
          aria-label={t("field_category")}
          value={filters.categoryId ?? ""}
          onChange={(e) => {
            update({ categoryId: e.target.value ? Number(e.target.value) : undefined });
          }}
        >
          <option value="">{t("all_categories")}</option>
          {categories.map((c) => (
            <option key={c.id} value={c.id}>
              {c.emoji} {categoryName(c, lang)}
            </option>
          ))}
        </select>
        <select
          aria-label={t("all_kinds")}
          value={filters.kind ?? ""}
          onChange={(e) => {
            update({ kind: (e.target.value || undefined) as Kind | undefined });
          }}
        >
          <option value="">{t("all_kinds")}</option>
          <option value="expense">{t("kind_expense")}</option>
          <option value="income">{t("kind_income")}</option>
        </select>
        {shared && (
          <select
            aria-label={t("members")}
            value={filters.memberId ?? ""}
            onChange={(e) => {
              update({ memberId: e.target.value ? Number(e.target.value) : undefined });
            }}
          >
            <option value="">{t("all_members")}</option>
            {members.map((m) => (
              <option key={m.user_id} value={m.user_id}>
                {personName(m)}
              </option>
            ))}
          </select>
        )}
        <label className="date-field">
          <span>{t("date_from")}</span>
          <input
            type="date"
            max={filters.dateTo ?? today}
            value={filters.dateFrom ?? ""}
            onChange={(e) => {
              update({ dateFrom: e.target.value || undefined });
            }}
          />
        </label>
        <label className="date-field">
          <span>{t("date_to")}</span>
          <input
            type="date"
            min={filters.dateFrom}
            max={today}
            value={filters.dateTo ?? ""}
            onChange={(e) => {
              update({ dateTo: e.target.value || undefined });
            }}
          />
        </label>
        {hasFilters && (
          <button
            className="link"
            onClick={() => {
              haptic.tap();
              setFilters({ spaceId: space.id });
            }}
          >
            {t("clear_filters")}
          </button>
        )}
      </div>

      <TxList
        key={JSON.stringify(filters)}
        filters={filters}
        spaceId={space.id}
        categories={categories}
      />
    </>
  );
}

/** Items with the local day as a header on the first record of each day. */
function withDayHeaders(
  items: readonly Transaction[],
  tz: string,
): { tx: Transaction; header: string | null }[] {
  return items.map((tx, i) => {
    const day = localDay(tx.occurred_at, tz);
    const prev = items[i - 1];
    return { tx, header: prev && localDay(prev.occurred_at, tz) === day ? null : day };
  });
}

/** One filter combination = one list (remounted by key when the filters change). */
function TxList({
  filters,
  spaceId,
  categories,
}: {
  filters: TransactionFilters;
  spaceId: number;
  categories: Category[];
}) {
  const { client, me, today } = useApp();
  const { lang, t } = useI18n();
  const [list, setList] = useState<ListState>(EMPTY);
  const [open, setOpen] = useState<Transaction | null>(null);
  const sentinel = useRef<HTMLDivElement>(null);
  const tz = me.timezone;

  const fetchPage = useCallback(
    (cursor: string | null) =>
      client.transactions(filters, cursor ?? undefined).then(
        (page) => {
          setList((s) => ({
            items: cursor ? [...s.items, ...page.items] : page.items,
            cursor: page.next_cursor,
            loading: false,
            error: undefined,
          }));
        },
        (error: unknown) => {
          setList((s) => ({ ...s, loading: false, error }));
        },
      ),
    [client, filters],
  );

  const loadMore = useCallback(
    (cursor: string | null) => {
      setList((s) => ({ ...s, loading: true, error: undefined }));
      void fetchPage(cursor);
    },
    [fetchPage],
  );

  useEffect(() => {
    void fetchPage(null);
  }, [fetchPage]);

  // Infinite scroll: fetch the next page when the sentinel scrolls into view.
  useEffect(() => {
    const node = sentinel.current;
    if (!node || list.loading || list.cursor === null || list.error !== undefined) return;
    const cursor = list.cursor;
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) {
        observer.disconnect();
        loadMore(cursor);
      }
    });
    observer.observe(node);
    return () => {
      observer.disconnect();
    };
  }, [list.loading, list.cursor, list.error, loadMore]);

  return (
    <>
      <ul className="tx-list">
        {withDayHeaders(list.items, tz).map(({ tx, header }) => {
          return [
            header !== null && (
              <li className="day-header" key={`d-${header}`}>
                {formatDayHeader(header, today, lang, {
                  today: t("today"),
                  yesterday: t("yesterday"),
                })}
              </li>
            ),
            header,
            <li key={tx.id}>
              <button
                className="tx"
                onClick={() => {
                  haptic.tap();
                  setOpen(tx);
                }}
              >
                <span className="tx-icon">{tx.category?.emoji ?? "•"}</span>
                <span className="tx-main">
                  <span className="tx-title">
                    {tx.merchant ?? (tx.category ? categoryName(tx.category, lang) : t("uncategorized"))}
                  </span>
                  <span className="tx-sub muted">
                    {formatTime(tx.occurred_at, tz)}
                    {tx.author ? ` · ${personName(tx.author)}` : ""}
                    {tx.note ? ` · ${tx.note}` : ""}
                  </span>
                </span>
                <span className={`tx-amount ${tx.kind}`}>
                  {tx.kind === "income" ? "+" : "−"}
                  {formatMoney(tx.amount_minor, tx.currency, lang)}
                  {tx.base_amount_minor === null && (
                    <span className="tx-sub muted">{t("rate_pending")}</span>
                  )}
                </span>
              </button>
            </li>,
          ];
        })}
      </ul>

      {list.error !== undefined && (
        <ErrorView
          error={list.error}
          onRetry={() => {
            loadMore(list.cursor);
          }}
        />
      )}
      {list.loading && <Loading />}
      {!list.loading && list.error === undefined && list.items.length === 0 && (
        <p className="center muted">{t("empty_list")}</p>
      )}
      {!list.loading && list.cursor === null && list.items.length > 0 && (
        <p className="center muted small">{t("end_of_list")}</p>
      )}
      <div ref={sentinel} className="sentinel" />

      {open && (
        <TransactionSheet
          tx={open}
          categories={categories}
          onClose={() => {
            setOpen(null);
          }}
          onChanged={(changed) => {
            setOpen(null);
            setList((s) => ({
              ...s,
              items:
                changed === null || changed.space_id !== spaceId
                  ? s.items.filter((i) => i.id !== open.id)
                  : s.items.map((i) => (i.id === changed.id ? changed : i)),
            }));
          }}
        />
      )}
    </>
  );
}
