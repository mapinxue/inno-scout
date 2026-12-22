"use client";

import { CheckCircle2, CircleSlash, Cpu } from "lucide-react";
import type { EngineInfo, RuntimeEngine } from "@/types/patrol";

export const ENGINE_KINDS: RuntimeEngine[] = ["builtin", "codex", "claude_code"];

export function engineLabel(kind: RuntimeEngine, isZh: boolean): string {
  if (kind === "codex") return "Codex CLI";
  if (kind === "claude_code") return "Claude Code CLI";
  return isZh ? "内置分析器" : "Built-in";
}

export function engineShortLabel(kind: RuntimeEngine | undefined): string {
  if (kind === "codex") return "codex";
  if (kind === "claude_code") return "claude_code";
  return "builtin";
}

const ENGINE_HINTS: Record<RuntimeEngine, { zh: string; en: string }> = {
  builtin: {
    zh: "本地规则 / PydanticAI，无需外部 CLI",
    en: "Local rules / PydanticAI, no external CLI",
  },
  codex: { zh: "调用本机 Codex CLI 执行", en: "Runs via local Codex CLI" },
  claude_code: { zh: "调用本机 Claude Code CLI 执行", en: "Runs via local Claude Code CLI" },
};

export function normalizeEngines(engines: EngineInfo[]): EngineInfo[] {
  return ENGINE_KINDS.map((kind) => {
    const found = engines.find((e) => e.kind === kind);
    return (
      found ?? {
        kind,
        available: kind === "builtin",
        detail: "",
      }
    );
  });
}

interface EngineSelectorProps {
  engines: EngineInfo[];
  value: RuntimeEngine;
  onChange: (engine: RuntimeEngine) => void;
  isZh: boolean;
  title?: string;
  hint?: string;
  hideTitle?: boolean;
}

export function EngineSelector({
  engines,
  value,
  onChange,
  isZh,
  title,
  hint,
  hideTitle,
}: EngineSelectorProps) {
  const options = normalizeEngines(engines);
  return (
    <div>
      {!hideTitle && (
        <div className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold text-[#3e3446]">
          <Cpu className="h-3.5 w-3.5 text-[#2563eb]" />
          {title ?? (isZh ? "执行引擎" : "Execution Engine")}
        </div>
      )}
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
        {options.map((eng) => {
          const selected = value === eng.kind;
          const version =
            eng.available && eng.version ? `v${eng.version.replace(/^v/i, "")}` : "";
          return (
            <button
              key={eng.kind}
              type="button"
              onClick={() => onChange(eng.kind)}
              aria-pressed={selected}
              className={`rounded-md border px-3 py-2 text-left transition ${
                selected
                  ? "border-[#2563eb] bg-[#eff6ff] shadow-xs"
                  : "border-[#e2dfec] bg-white hover:border-[#93c5fd] hover:bg-[#faf9fc]"
              }`}
            >
              <div className="flex items-center justify-between gap-1.5">
                <span
                  className={`text-xs font-semibold ${
                    selected ? "text-[#1d4ed8]" : "text-[#1d1729]"
                  }`}
                >
                  {engineLabel(eng.kind, isZh)}
                </span>
                {eng.available ? (
                  <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-500" />
                ) : (
                  <CircleSlash className="h-3.5 w-3.5 shrink-0 text-[#b2abc2]" />
                )}
              </div>
              <div className="mt-0.5 text-[10.5px] leading-snug text-[#6e6580]">
                {eng.available
                  ? version || (eng.detail || ENGINE_HINTS[eng.kind][isZh ? "zh" : "en"])
                  : isZh
                    ? "不可用（未检测到 CLI）"
                    : "Unavailable (CLI not found)"}
              </div>
            </button>
          );
        })}
      </div>
      {hint && <p className="mt-1.5 text-[11px] text-[#8b829c]">{hint}</p>}
    </div>
  );
}
