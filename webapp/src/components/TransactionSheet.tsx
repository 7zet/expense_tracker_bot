import { useState } from "react";

import type { Category, Transaction } from "../api/schemas";
import type { TransactionPatch } from "../api/client";
import { useApp } from "../context";
import { useI18n } from "../i18n";
import { formatDayHeader, formatTime, localDay } from "../lib/dates";
import { errorKey } from "../lib/errors";
import { categoryName, personName } from "../lib/labels";
import { formatMoney } from "../lib/money";
import { confirmDialog, haptic, useBackButton, useMainButton } from "../telegram";

/** Record details + light edit (category, space, note) and delete. `null` = deleted. */
export function TransactionSheet({
  tx,
  categories,
  onClose,
  onChanged,
}: {
  tx: Transaction;
  categories: Category[];
  onClose: () => void;
  onChanged: (tx: Transaction | null) => void;
}) {
  const { client, me, spaces, today } = useApp();
  const { lang, t } = useI18n();
  const [categoryId, setCategoryId] = useState<number | null>(tx.category?.id ?? null);
  const [spaceId, setSpaceId] = useState(tx.space_id);
  const [note, setNote] = useState(tx.note ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(undefined);

  useBackButton(onClose);

  const movingSpace = spaceId !== tx.space_id;
  const patch: TransactionPatch = {};
  if (movingSpace) patch.space_id = spaceId;
  else if (categoryId !== null && categoryId !== (tx.category?.id ?? null)) patch.category_id = categoryId;
  if (note.trim() !== (tx.note ?? "")) patch.note = note.trim() || null;
  const dirty = Object.keys(patch).length > 0;

  const save = (): void => {
    if (!dirty || busy) return;
    setBusy(true);
    client.patchTransaction(tx.id, patch).then(
      (updated) => {
        haptic.success();
        onChanged(updated);
      },
      (e: unknown) => {
        haptic.error();
        setError(e);
        setBusy(false);
      },
    );
  };

  const remove = async (): Promise<void> => {
    if (!(await confirmDialog(t("delete_confirm")))) return;
    setBusy(true);
    try {
      await client.deleteTransaction(tx.id);
      haptic.success();
      onChanged(null);
    } catch (e) {
      haptic.error();
      setError(e);
      setBusy(false);
    }
  };

  const usesMainButton = useMainButton(
    tx.can_edit && dirty ? { text: t("save"), onClick: save, busy } : null,
  );
  const targets = spaces.filter((s) => s.permissions.add_record && !s.archived);
  const day = localDay(tx.occurred_at, me.timezone);

  return (
    <div className="sheet" role="dialog" aria-modal="true" aria-label={t("edit_title")}>
      <div className="sheet-body">
        <div className="row-between">
          <h2 className="card-title">{t("edit_title")}</h2>
          <button className="link" onClick={onClose} aria-label="close">
            ✕
          </button>
        </div>
        <div className={`hero ${tx.kind}`}>
          {tx.kind === "income" ? "+" : "−"}
          {formatMoney(tx.amount_minor, tx.currency, lang)}
        </div>
        {tx.currency !== tx.base_currency && tx.base_amount_minor !== null && tx.fx_rate && (
          <div className="muted small">
            ≈ {formatMoney(tx.base_amount_minor, tx.base_currency, lang)} ·{" "}
            {t("original_amount", {
              amount: formatMoney(tx.amount_minor, tx.currency, lang),
              rate: tx.fx_rate,
            })}
            {tx.fx_stale ? ` · ⚠️ ${t("stale_rate")}` : ""}
          </div>
        )}
        {tx.base_amount_minor === null && <div className="muted small">⏳ {t("rate_pending")}</div>}
        <div className="muted top-gap">
          {tx.merchant ? `📍 ${tx.merchant} · ` : ""}🕐{" "}
          {formatDayHeader(day, today, lang, { today: t("today"), yesterday: t("yesterday") })}{" "}
          {formatTime(tx.occurred_at, me.timezone)}
        </div>
        {tx.author && (
          <div className="muted small">👤 {t("added_by", { name: personName(tx.author) })}</div>
        )}

        {tx.can_edit ? (
          <div className="form">
            {tx.created_by_me && targets.length > 1 && (
              <label>
                <span>{t("field_space")}</span>
                <select
                  value={spaceId}
                  disabled={busy}
                  onChange={(e) => {
                    haptic.select();
                    setSpaceId(Number(e.target.value));
                  }}
                >
                  {targets.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {!movingSpace && (
              <label>
                <span>{t("field_category")}</span>
                <select
                  value={categoryId ?? ""}
                  disabled={busy}
                  onChange={(e) => {
                    haptic.select();
                    setCategoryId(e.target.value ? Number(e.target.value) : null);
                  }}
                >
                  {categoryId === null && <option value="">{t("uncategorized")}</option>}
                  {(["expense", "income"] as const).map((kind) => (
                    <optgroup key={kind} label={t(kind === "expense" ? "kind_expense" : "kind_income")}>
                      {categories
                        .filter((c) => c.kind === kind)
                        .map((c) => (
                          <option key={c.id} value={c.id}>
                            {c.emoji} {categoryName(c, lang)}
                          </option>
                        ))}
                    </optgroup>
                  ))}
                </select>
              </label>
            )}
            <label>
              <span>{t("field_note")}</span>
              <textarea
                rows={2}
                maxLength={256}
                placeholder={t("note_placeholder")}
                value={note}
                disabled={busy}
                onChange={(e) => {
                  setNote(e.target.value);
                }}
              />
            </label>
            {!usesMainButton && dirty && (
              <button className="btn" disabled={busy} onClick={save}>
                {t("save")}
              </button>
            )}
          </div>
        ) : (
          <p className="notice">{t("read_only_record")}</p>
        )}
        {tx.note && !tx.can_edit && <p>📝 {tx.note}</p>}
        {error !== undefined && <p className="error">{t(errorKey(error))}</p>}
        {tx.can_delete && (
          <button className="btn danger" disabled={busy} onClick={() => void remove()}>
            {t("delete")}
          </button>
        )}
      </div>
    </div>
  );
}
