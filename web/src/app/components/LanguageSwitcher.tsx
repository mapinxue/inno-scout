"use client";

import { Globe } from "lucide-react";
import { useI18n } from "@/i18n/I18nProvider";
import type { LocaleMode } from "@/i18n/messages";

export function LanguageSwitcher() {
  const { mode, locale, setMode, t } = useI18n();

  return (
    <div
      className="inline-flex h-7 items-center gap-1 rounded-md border border-[#dcd8e6] bg-white px-2 text-[12px] text-[#4b4259] hover:bg-[#f7f6fa]"
      title={t("common.language")}
    >
      <Globe className="h-3.5 w-3.5 shrink-0 text-[#6e6580]" />
      <select
        value={mode}
        onChange={(e) => setMode(e.target.value as LocaleMode)}
        aria-label={t("common.language")}
        className="cursor-pointer bg-transparent font-medium text-[#2b223d] outline-none"
      >
        <option value="auto">
          {t("common.langAuto")} ({locale === "zh" ? "中文" : "EN"})
        </option>
        <option value="zh">{t("common.langZh")}</option>
        <option value="en">{t("common.langEn")}</option>
      </select>
    </div>
  );
}
