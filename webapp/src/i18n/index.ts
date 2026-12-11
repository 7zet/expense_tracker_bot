import { createContext, useContext } from "react";

import { en, type MessageKey } from "./en";
import { uz } from "./uz";

export type Lang = "uz" | "en";
export type { MessageKey };

const DICTIONARIES: Readonly<Record<Lang, Readonly<Record<MessageKey, string>>>> = { en, uz };

export type Translate = (key: MessageKey, vars?: Readonly<Record<string, string | number>>) => string;

export function translator(lang: Lang): Translate {
  const dict = DICTIONARIES[lang];
  return (key, vars) => {
    let text = dict[key];
    if (vars) {
      for (const [name, value] of Object.entries(vars)) {
        text = text.replaceAll(`{${name}}`, String(value));
      }
    }
    return text;
  };
}

/** Telegram `language_code` ("en-US", "uz", "ru") → a supported UI language (uz default). */
export function pickLang(code: string | undefined | null): Lang {
  return code?.toLowerCase().startsWith("en") === true ? "en" : "uz";
}

export interface I18nValue {
  lang: Lang;
  t: Translate;
}

export const I18nContext = createContext<I18nValue>({ lang: "uz", t: translator("uz") });

export function useI18n(): I18nValue {
  return useContext(I18nContext);
}
