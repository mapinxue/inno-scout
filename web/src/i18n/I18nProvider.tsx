"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import {
  Locale,
  LocaleMode,
  MessageKey,
  messages,
  resolveLocaleFromLang,
} from "./messages";

const STORAGE_KEY = "inno_scout_locale_mode";
const COOKIE_KEY = "inno_scout_locale";

interface I18nContextValue {
  mode: LocaleMode;
  locale: Locale;
  setMode: (mode: LocaleMode) => void;
  t: (key: MessageKey, vars?: Record<string, string | number>) => string;
}

const I18nContext = createContext<I18nContextValue | null>(null);

function detectBrowserLocale(): Locale {
  if (typeof navigator === "undefined") return "en";
  const candidates = navigator.languages?.length ? navigator.languages : [navigator.language];
  for (const lang of candidates) {
    if (lang) return resolveLocaleFromLang(lang);
  }
  return "en";
}

function persistMode(mode: LocaleMode) {
  try {
    localStorage.setItem(STORAGE_KEY, mode);
  } catch {
    // ignore storage errors
  }
  document.cookie = `${COOKIE_KEY}=${mode}; path=/; max-age=31536000; samesite=lax`;
}

export function I18nProvider({
  initialMode = "auto",
  initialLocale = "zh",
  children,
}: {
  initialMode?: LocaleMode;
  initialLocale?: Locale;
  children: React.ReactNode;
}) {
  const [mode, setModeState] = useState<LocaleMode>(initialMode);
  const [locale, setLocale] = useState<Locale>(initialLocale);

  // 客户端初始化 + 监听浏览器语言自动变化事件
  useEffect(() => {
    let activeMode: LocaleMode = initialMode;
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved === "auto" || saved === "zh" || saved === "en") {
        activeMode = saved;
        setModeState(saved);
      }
    } catch {
      // ignore
    }

    const syncLocale = (m: LocaleMode) => {
      const resolved = m === "auto" ? detectBrowserLocale() : m;
      setLocale(resolved);
      document.documentElement.lang = resolved === "zh" ? "zh-CN" : "en";
    };

    syncLocale(activeMode);

    const onLanguageChange = () => {
      let currentMode: LocaleMode = activeMode;
      try {
        const saved = localStorage.getItem(STORAGE_KEY);
        if (saved === "auto" || saved === "zh" || saved === "en") {
          currentMode = saved;
        }
      } catch {
        // ignore
      }
      if (currentMode === "auto") {
        syncLocale("auto");
      }
    };

    window.addEventListener("languagechange", onLanguageChange);
    return () => window.removeEventListener("languagechange", onLanguageChange);
  }, [initialMode]);

  const setMode = useCallback((nextMode: LocaleMode) => {
    setModeState(nextMode);
    persistMode(nextMode);
    const resolved = nextMode === "auto" ? detectBrowserLocale() : nextMode;
    setLocale(resolved);
    document.documentElement.lang = resolved === "zh" ? "zh-CN" : "en";
  }, []);

  const t = useCallback(
    (key: MessageKey, vars?: Record<string, string | number>): string => {
      let text: string = messages[locale][key] ?? messages.en[key] ?? key;
      if (vars) {
        for (const [k, v] of Object.entries(vars)) {
          text = text.replaceAll(`{${k}}`, String(v));
        }
      }
      return text;
    },
    [locale],
  );

  const value = useMemo(
    () => ({ mode, locale, setMode, t }),
    [mode, locale, setMode, t],
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nContextValue {
  const ctx = useContext(I18nContext);
  if (!ctx) {
    throw new Error("useI18n must be used within I18nProvider");
  }
  return ctx;
}
