/**
 * Thin typed wrapper around the official Telegram Mini App SDK (telegram-web-app.js, loaded in
 * index.html). Outside Telegram (plain browser) every call is a safe no-op.
 * https://core.telegram.org/bots/webapps
 */
import { useEffect, useRef } from "react";

interface BottomButton {
  setText(text: string): BottomButton;
  show(): BottomButton;
  hide(): BottomButton;
  enable(): BottomButton;
  disable(): BottomButton;
  showProgress(leaveActive?: boolean): BottomButton;
  hideProgress(): BottomButton;
  onClick(cb: () => void): BottomButton;
  offClick(cb: () => void): BottomButton;
}

interface BackButton {
  show(): BackButton;
  hide(): BackButton;
  onClick(cb: () => void): BackButton;
  offClick(cb: () => void): BackButton;
}

interface HapticFeedback {
  impactOccurred(style: "light" | "medium" | "heavy" | "rigid" | "soft"): void;
  notificationOccurred(type: "error" | "success" | "warning"): void;
  selectionChanged(): void;
}

interface WebApp {
  initData: string;
  initDataUnsafe: { user?: { id: number; language_code?: string } };
  colorScheme: "light" | "dark";
  version: string;
  ready(): void;
  expand(): void;
  isVersionAtLeast(version: string): boolean;
  setHeaderColor?(color: string): void;
  showConfirm?(message: string, cb: (ok: boolean) => void): void;
  onEvent(event: "themeChanged", cb: () => void): void;
  offEvent(event: "themeChanged", cb: () => void): void;
  MainButton: BottomButton;
  BackButton: BackButton;
  HapticFeedback: HapticFeedback;
}

declare global {
  interface Window {
    Telegram?: { WebApp?: WebApp };
  }
}

export function webApp(): WebApp | undefined {
  return window.Telegram?.WebApp;
}

/** True when running inside a Telegram client (signed initData present). */
export function insideTelegram(): boolean {
  return (webApp()?.initData ?? "") !== "";
}

/**
 * The raw initData string sent as `Authorization: tma <initData>`.
 * Local Vite dev only: falls back to VITE_DEV_INIT_DATA (see README); `import.meta.env.DEV` is
 * a build-time `false` in production, so the branch is removed from real builds (and the Vite
 * config refuses to build while that variable is set).
 */
export function getInitData(): string {
  const real = webApp()?.initData ?? "";
  if (real !== "") return real;
  if (import.meta.env.DEV) return (import.meta.env.VITE_DEV_INIT_DATA as string | undefined) ?? "";
  return "";
}

export function telegramLanguage(): string | undefined {
  return webApp()?.initDataUnsafe.user?.language_code;
}

export function initTelegram(): void {
  const app = webApp();
  if (!app) return;
  app.ready();
  app.expand();
  app.setHeaderColor?.("secondary_bg_color");
  syncColorScheme();
  app.onEvent("themeChanged", syncColorScheme);
}

/** Telegram sets --tg-theme-* CSS variables itself; we only mirror light/dark for CSS. */
function syncColorScheme(): void {
  const scheme = webApp()?.colorScheme;
  if (scheme) document.documentElement.dataset.theme = scheme;
}

export const haptic = {
  tap(): void {
    webApp()?.HapticFeedback.impactOccurred("light");
  },
  select(): void {
    webApp()?.HapticFeedback.selectionChanged();
  },
  success(): void {
    webApp()?.HapticFeedback.notificationOccurred("success");
  },
  error(): void {
    webApp()?.HapticFeedback.notificationOccurred("error");
  },
};

export function confirmDialog(message: string): Promise<boolean> {
  const app = webApp();
  if (app?.showConfirm && insideTelegram()) {
    return new Promise((resolve) => {
      app.showConfirm?.(message, resolve);
    });
  }
  return Promise.resolve(window.confirm(message));
}

/** Show Telegram's BackButton while `onBack` is set. */
export function useBackButton(onBack: (() => void) | null): void {
  const handler = useRef(onBack);
  useEffect(() => {
    handler.current = onBack;
  });
  const visible = onBack !== null;
  useEffect(() => {
    const button = webApp()?.BackButton;
    if (!button || !visible) return;
    const click = (): void => handler.current?.();
    button.onClick(click).show();
    return () => {
      button.offClick(click).hide();
    };
  }, [visible]);
}

/** Telegram's MainButton (bottom bar) while `options` is set; returns whether it is used. */
export function useMainButton(
  options: { text: string; onClick: () => void; busy?: boolean } | null,
): boolean {
  const handler = useRef(options?.onClick);
  useEffect(() => {
    handler.current = options?.onClick;
  });
  const button = insideTelegram() ? webApp()?.MainButton : undefined;
  const text = options?.text;
  const busy = options?.busy === true;
  useEffect(() => {
    if (!button || text === undefined) return;
    const click = (): void => handler.current?.();
    button.setText(text).onClick(click).show();
    return () => {
      button.offClick(click).hideProgress().hide();
    };
  }, [button, text]);
  useEffect(() => {
    if (!button || text === undefined) return;
    if (busy) button.showProgress(false).disable();
    else button.hideProgress().enable();
  }, [button, text, busy]);
  return button !== undefined && text !== undefined;
}
