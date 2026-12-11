import type { Space } from "../api/schemas";
import { Card, ErrorView, Loading } from "../components/common";
import { useApp } from "../context";
import { useI18n } from "../i18n";
import { addDays, formatDay, localDay } from "../lib/dates";
import { ROLE_KEY, SPACE_ICON, SPACE_TYPE_KEY, personName } from "../lib/labels";
import { useAsync } from "../lib/useAsync";

/** Space info and members — read-only here; management stays in the bot (/spaces). */
export function SpaceSettings({ space }: { space: Space }) {
  const { client, me } = useApp();
  const { lang, t } = useI18n();
  const state = useAsync(() => client.space(space.id), `space:${space.id}`);
  if (state.error !== undefined) return <ErrorView error={state.error} onRetry={state.reload} />;
  const detail = state.data;
  if (!detail) return <Loading />;

  const tz = me.timezone;
  return (
    <>
      <Card>
        <h2 className="card-title">
          {SPACE_ICON[detail.type]} {detail.name}
        </h2>
        <div className="muted small">
          {t(SPACE_TYPE_KEY[detail.type])}
          {detail.is_active ? ` · ✅ ${t("active_in_bot")}` : ""}
          {detail.archived ? ` · 🗄 ${t("archived")}` : ""}
        </div>
        <dl className="facts">
          <dt>{t("your_role")}</dt>
          <dd>{t(ROLE_KEY[detail.role])}</dd>
          <dt>{t("base_currency")}</dt>
          <dd>{detail.base_currency}</dd>
          {detail.starts_at && detail.ends_at && (
            <>
              <dt>{t("trip_dates")}</dt>
              <dd>
                {formatDay(localDay(detail.starts_at, tz), lang)} –{" "}
                {/* ends_at is the local midnight *after* the last day */}
                {formatDay(addDays(localDay(detail.ends_at, tz), -1), lang)}
              </dd>
            </>
          )}
          {detail.description && (
            <>
              <dt>{t("description")}</dt>
              <dd>{detail.description}</dd>
            </>
          )}
        </dl>
      </Card>
      {detail.type !== "personal" && (
        <Card title={`${t("members")} · ${detail.members.length}`}>
          <ul className="members">
            {detail.members.map((m) => (
              <li key={m.user_id} className="row-between line">
                <span>
                  {personName(m)}
                  {m.is_me ? <span className="muted"> ({t("you")})</span> : null}
                </span>
                <span className={`badge role-${m.role}`}>{t(ROLE_KEY[m.role])}</span>
              </li>
            ))}
          </ul>
          <p className="muted small">
            {detail.permissions.manage_members ? t("manage_in_bot") : t("view_only_members")}
          </p>
        </Card>
      )}
    </>
  );
}
