"use client";

import { CheckCircle2, CircleSlash, Cpu } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";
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
        <Label className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold text-slate-700">
          <Cpu className="h-3.5 w-3.5 text-primary" />
          {title ?? (isZh ? "执行引擎" : "Execution Engine")}
        </Label>
      )}
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
        {options.map((eng) => {
          const selected = value === eng.kind;
          const version =
            eng.available && eng.version ? `v${eng.version.replace(/^v/i, "")}` : "";
          return (
            <Button
              key={eng.kind}
              type="button"
              variant="outline"
              onClick={() => onChange(eng.kind)}
              aria-pressed={selected}
              className={cn(
                "h-auto flex-col items-stretch justify-start gap-1 whitespace-normal rounded-md px-3 py-2 text-left font-normal shadow-none",
                selected
                  ? "border-primary bg-primary/5 ring-1 ring-primary hover:bg-primary/5"
                  : "border-border bg-white hover:border-primary/40 hover:bg-slate-50",
              )}
            >
              <span className="flex w-full items-center justify-between gap-1.5">
                <span
                  className={cn(
                    "text-xs font-semibold",
                    selected ? "text-primary" : "text-foreground",
                  )}
                >
                  {engineLabel(eng.kind, isZh)}
                </span>
                {eng.available ? (
                  <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-500" />
                ) : (
                  <CircleSlash className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                )}
              </span>
              <span className="flex w-full flex-wrap items-center gap-1 text-[10.5px] leading-snug text-muted-foreground">
                {eng.available ? (
                  <>
                    {version && (
                      <Badge variant="secondary" className="px-1.5 py-0 text-[9.5px] font-medium">
                        {version}
                      </Badge>
                    )}
                    <span className="break-words">
                      {eng.detail || ENGINE_HINTS[eng.kind][isZh ? "zh" : "en"]}
                    </span>
                  </>
                ) : (
                  <span>
                    {isZh ? "不可用（未检测到 CLI）" : "Unavailable (CLI not found)"}
                  </span>
                )}
              </span>
            </Button>
          );
        })}
      </div>
      {hint && <p className="mt-1.5 text-[11px] text-muted-foreground">{hint}</p>}
    </div>
  );
}
