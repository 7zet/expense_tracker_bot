import { lazy, Suspense, useEffect, useMemo, useState } from "react";

import { createClient } from "./api/client";
import { ErrorView, Loading } from "./components/common";
import { AppContext, type AppValue } from "./context";
import { I18nContext, type Lang, type MessageKey, pickLang, translator, useI18n } from "./i18n";
import { localDay } from "./lib/dates";
import { SPACE_ICON } from "./lib/labels";
import { useAsync } from "./lib/useAsync";
import { Overview } from "./screens/Overview";
import { SpaceSettings } from "./screens/SpaceSettings";
import { Transactions } from "./screens/Transactions";
import { getInitData, haptic, telegramLanguage, useBackButton } from "./telegram";

// The donut chart (Recharts) is a separate chunk, fetched when the tab is first opened.
const Categories = lazy(() =>
  import("./screens/Categories").then((m) => ({ default: m.Categories })),
);

type Tab = "overview" | "categories" | "transactions" | "space";

const TABS: readonly { tab: Tab; icon: string; label: MessageKey }[] = [
  { tab: "overview", icon: "📊", label: "tab_overview" },
  { tab: "categories", icon: "🍩", label: "tab_categories" },
  { tab: "transactions", icon: "🧾", label: "tab_transactions" },
  { tab: "space", icon: "👥", label: "tab_space" },
];

export function App() {
  const initData = getInitData();
  const client = useMemo(() => createClient({ initData }), [initData]);
  const boot = useAsync(
    () => Promise.all([client.me(), client.spaces(true)]),
    initData ? "boot" : "no-init-data",
  );
  const lang: Lang = boot.data?.[0].language ?? pickLang(telegramLanguage());
  const i18n = useMemo(() => ({ lang, t: translator(lang) }), [lang]);

  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

  let content;
  if (!initData) content = <p className="center">{i18n.t("open_in_telegram")}</p>;
  else if (boot.error !== undefined) content = <ErrorView error={boot.error} onRetry={boot.reload} />;
  else if (!boot.data) content = <Loading />;
  else {
    const [me, spaces] = boot.data;
    content = (
      <Dashboard
        value={{ client, me, spaces, today: localDay(new Date(), me.timezone) }}
      />
    );
  }
  return <I18nContext.Provider value={i18n}>{content}</I18nContext.Provider>;
}

function Dashboard({ value }: { value: AppValue }) {
  const { me, spaces } = value;
  const { t } = useI18n();
  const live = spaces.filter((s) => !s.archived);
  const [spaceId, setSpaceId] = useState<number>(
    me.active_space_id ?? live[0]?.id ?? spaces[0]?.id ?? 0,
  );
  const [tab, setTab] = useState<Tab>("overview");
  const [categoryFilter, setCategoryFilter] = useState<number | undefined>(undefined);
  const space = spaces.find((s) => s.id === spaceId) ?? spaces[0];

  useBackButton(
    tab === "overview"
      ? null
      : () => {
          setTab("overview");
        },
  );

  const go = (next: Tab): void => {
    if (next === tab) return;
    haptic.select();
    if (next !== "transactions") setCategoryFilter(undefined);
    setTab(next);
    window.scrollTo(0, 0);
  };

  return (
    <AppContext.Provider value={value}>
      <>
            <header className="topbar">
              <select
                className="space-switcher"
                aria-label={t("field_space")}
                value={spaceId}
                onChange={(e) => {
                  haptic.select();
                  setSpaceId(Number(e.target.value));
                  setCategoryFilter(undefined);
                }}
              >
                {live.map((s) => (
                  <option key={s.id} value={s.id}>
                    {SPACE_ICON[s.type]} {s.name}
                    {s.is_active ? " ✅" : ""}
                  </option>
                ))}
                {spaces.some((s) => s.archived) && (
                  <optgroup label={`🗄 ${t("archived")}`}>
                    {spaces
                      .filter((s) => s.archived)
                      .map((s) => (
                        <option key={s.id} value={s.id}>
                          {SPACE_ICON[s.type]} {s.name}
                        </option>
                      ))}
                  </optgroup>
                )}
              </select>
            </header>
            <main className="content">
              {!space ? null : tab === "overview" ? (
                <Overview key={space.id} space={space} />
              ) : tab === "categories" ? (
                <Suspense fallback={<Loading />}>
                <Categories
                  key={space.id}
                  space={space}
                  onOpenCategory={(id) => {
                    setCategoryFilter(id);
                    setTab("transactions");
                    window.scrollTo(0, 0);
                  }}
                />
                </Suspense>
              ) : tab === "transactions" ? (
                <Transactions
                  key={`${space.id}:${categoryFilter ?? ""}`}
                  space={space}
                  {...(categoryFilter !== undefined ? { initialCategoryId: categoryFilter } : {})}
                />
              ) : (
                <SpaceSettings key={space.id} space={space} />
              )}
            </main>
            <nav className="tabbar">
              {TABS.map((item) => (
                <button
                  key={item.tab}
                  className={item.tab === tab ? "active" : ""}
                  aria-current={item.tab === tab ? "page" : undefined}
                  onClick={() => {
                    go(item.tab);
                  }}
                >
                  <span aria-hidden="true">{item.icon}</span>
                  <span>{t(item.label)}</span>
                </button>
              ))}
            </nav>
      </>
    </AppContext.Provider>
  );
}

