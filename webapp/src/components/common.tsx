import type { ReactNode } from "react";

import { useI18n } from "../i18n";
import { errorKey } from "../lib/errors";
import { haptic } from "../telegram";

export function Loading() {
  const { t } = useI18n();
  return (
    <div className="center muted" role="status">
      {t("loading")}
    </div>
  );
}

export function ErrorView({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useI18n();
  return (
    <div className="center">
      <p>{t(errorKey(error))}</p>
      {onRetry && (
        <button className="btn" onClick={onRetry}>
          {t("retry")}
        </button>
      )}
    </div>
  );
}

export function Card({ title, children }: { title?: string; children: ReactNode }) {
  return (
    <section className="card">
      {title && <h2 className="card-title">{title}</h2>}
      {children}
    </section>
  );
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
}: {
  value: T;
  options: readonly { value: T; label: string }[];
  onChange: (value: T) => void;
}) {
  return (
    <div className="segmented" role="tablist">
      {options.map((o) => (
        <button
          key={o.value}
          role="tab"
          aria-selected={o.value === value}
          className={o.value === value ? "active" : ""}
          onClick={() => {
            if (o.value !== value) {
              haptic.select();
              onChange(o.value);
            }
          }}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
