import type { Metadata } from "next";
import { cookies, headers } from "next/headers";
import { I18nProvider } from "@/i18n/I18nProvider";
import { Locale, LocaleMode, resolveLocaleFromLang } from "@/i18n/messages";
import "./globals.css";

export const metadata: Metadata = {
  title: "inno-scout · AI Service Health & Security Patrol",
  description: "AI-powered automated patrol bot dashboard for internal service health and security",
};

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const cookieStore = await cookies();
  const headerStore = await headers();

  const saved = cookieStore.get("inno_scout_locale")?.value;
  const initialMode: LocaleMode =
    saved === "zh" || saved === "en" || saved === "auto" ? saved : "auto";

  let initialLocale: Locale;
  if (initialMode === "zh" || initialMode === "en") {
    initialLocale = initialMode;
  } else {
    const acceptLang = headerStore.get("accept-language");
    const primary = acceptLang?.split(",")[0]?.trim();
    initialLocale = resolveLocaleFromLang(primary);
  }

  return (
    <html lang={initialLocale === "zh" ? "zh-CN" : "en"}>
      <body className="bg-white text-slate-900 antialiased">
        <I18nProvider initialMode={initialMode} initialLocale={initialLocale}>
          {children}
        </I18nProvider>
      </body>
    </html>
  );
}
