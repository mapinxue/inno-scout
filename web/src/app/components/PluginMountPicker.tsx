"use client";

import { useCallback, useEffect, useState } from "react";
import { Puzzle, RefreshCw, X } from "lucide-react";
import { useI18n } from "@/i18n/I18nProvider";
import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Separator } from "@/components/ui/separator";
import type { PluginRecord } from "@/types/patrol";

interface PluginMountPickerProps {
  value: number[];
  onChange: (ids: number[]) => void;
  compact?: boolean;
  title?: string;
}

function checkboxId(id: number): string {
  return `plugin-mount-${id}`;
}

export function PluginMountPicker({
  value,
  onChange,
  compact = false,
  title,
}: PluginMountPickerProps) {
  const { locale } = useI18n();
  const isZh = locale === "zh";

  const [plugins, setPlugins] = useState<PluginRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadPlugins = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const resp = await fetch("/api/plugins", { cache: "no-store" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = (await resp.json()) as { plugins?: PluginRecord[] };
      setPlugins(Array.isArray(data.plugins) ? data.plugins : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadPlugins();
  }, [loadPlugins]);

  const toggle = (plugin: PluginRecord, checked: boolean) => {
    if (!plugin.enabled) return;
    if (checked) {
      if (!value.includes(plugin.id)) onChange([...value, plugin.id]);
    } else {
      onChange(value.filter((item) => item !== plugin.id));
    }
  };

  const removeChip = (id: number) => {
    onChange(value.filter((item) => item !== id));
  };

  const pluginById = new Map(plugins.map((p) => [p.id, p]));

  return (
    <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
      <div
        className={cn(
          "flex items-center justify-between gap-2",
          compact ? "px-2.5 py-1.5" : "px-3 py-2",
        )}
      >
        <div className="flex min-w-0 items-center gap-1.5">
          <Puzzle className="h-3.5 w-3.5 shrink-0 text-[#2563eb]" />
          <span
            className={cn(
              "truncate font-semibold text-slate-800",
              compact ? "text-[11.5px]" : "text-xs",
            )}
          >
            {title || (isZh ? "挂载插件技能（Agent Skills）" : "Mount plugin skills (Agent Skills)")}
          </span>
          {value.length > 0 && (
            <Badge
              variant="secondary"
              className="shrink-0 px-1.5 py-0 text-[10px] font-semibold text-[#1d4ed8]"
            >
              {isZh ? `已挂载 ${value.length} 个技能插件` : `${value.length} mounted`}
            </Badge>
          )}
        </div>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          onClick={() => void loadPlugins()}
          disabled={loading}
          className="h-5 w-5 shrink-0 text-slate-400 hover:text-slate-700 [&_svg]:size-3"
          title={isZh ? "刷新插件列表" : "Refresh plugins"}
        >
          <RefreshCw className={loading ? "animate-spin" : ""} />
        </Button>
      </div>

      <Separator />

      {/* 已选挂载 chips */}
      {value.length > 0 && (
        <div
          className={cn(
            "flex flex-wrap gap-1 border-b border-slate-200 bg-slate-50/60",
            compact ? "px-2 py-1.5" : "px-3 py-2",
          )}
        >
          {value.map((id) => {
            const plugin = pluginById.get(id);
            return (
              <Badge
                key={id}
                variant="secondary"
                className="max-w-full gap-1 border border-blue-200 bg-blue-50 px-2 py-0.5 text-[10.5px] font-medium text-[#1d4ed8]"
                title={plugin?.slug ?? `#${id}`}
              >
                <Puzzle className="h-3 w-3 shrink-0" />
                <span className="truncate">
                  {plugin ? plugin.name : `#${id}`}
                </span>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  onClick={() => removeChip(id)}
                  className="h-3.5 w-3.5 shrink-0 rounded-full p-0 text-blue-500 hover:bg-blue-100 hover:text-blue-800 [&_svg]:size-2.5"
                  aria-label={`Remove ${plugin?.name ?? id}`}
                >
                  <X />
                </Button>
              </Badge>
            );
          })}
        </div>
      )}

      {error && (
        <div className={cn("text-[11px] text-rose-600", compact ? "px-2.5 py-1.5" : "px-3 py-2")}>
          {isZh ? "加载插件列表失败：" : "Failed to load plugins: "}
          {error}
        </div>
      )}

      <div className={cn("overflow-y-auto py-1", compact ? "max-h-36" : "max-h-56")}>
        {!loading && plugins.length === 0 && !error && (
          <div className={cn("text-[11px] text-slate-400", compact ? "px-2.5 py-3" : "px-3 py-4")}>
            {isZh
              ? "暂无插件。请先到「插件」页面创建自定义插件。"
              : "No plugins yet. Create one in the Plugins page first."}
          </div>
        )}
        {plugins.map((plugin) => {
          const checked = value.includes(plugin.id);
          const disabled = !plugin.enabled;
          const id = checkboxId(plugin.id);
          return (
            <div
              key={plugin.id}
              className={cn(
                "flex items-start gap-2 pr-2 hover:bg-slate-50",
                compact ? "px-2.5 py-1" : "px-3 py-1.5",
                disabled && "opacity-60",
              )}
            >
              <label
                htmlFor={id}
                className={cn(
                  "flex min-w-0 flex-1 cursor-pointer items-start gap-2",
                  disabled && "cursor-not-allowed",
                )}
              >
                <Checkbox
                  id={id}
                  checked={checked}
                  disabled={disabled}
                  onCheckedChange={(next) => toggle(plugin, next === true)}
                  className="mt-0.5 h-3.5 w-3.5 shrink-0"
                />
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-1.5">
                    <span
                      className={cn(
                        "truncate font-medium text-slate-700",
                        compact ? "text-[11.5px]" : "text-xs",
                      )}
                      title={plugin.name}
                    >
                      {plugin.name}
                    </span>
                    <Badge
                      variant="secondary"
                      className={cn(
                        "shrink-0 rounded px-1.5 py-0 text-[9px] font-semibold uppercase",
                        plugin.runtime === "python"
                          ? "bg-sky-100 text-sky-800"
                          : "bg-indigo-100 text-indigo-800",
                      )}
                    >
                      {plugin.runtime === "python" ? "Python" : "TS"}
                    </Badge>
                    {disabled && (
                      <Badge
                        variant="secondary"
                        className="shrink-0 rounded bg-slate-100 px-1.5 py-0 text-[9px] font-medium text-slate-500"
                      >
                        {isZh ? "已停用" : "Disabled"}
                      </Badge>
                    )}
                  </span>
                  <span
                    className={cn(
                      "mt-0.5 block truncate text-slate-500",
                      compact ? "text-[10.5px]" : "text-[11px]",
                    )}
                    title={plugin.description || plugin.slug}
                  >
                    <code className="mr-1.5 rounded bg-slate-100 px-1 font-mono text-[10px] text-slate-600">
                      {plugin.slug}
                    </code>
                    {plugin.description}
                  </span>
                </span>
              </label>
            </div>
          );
        })}
      </div>

      {!compact && plugins.length > 0 && (
        <>
          <Separator />
          <div className="px-3 py-1.5 text-[10.5px] text-slate-400">
            {isZh
              ? "勾选后会作为 Agent Skill 挂载到项目，Agent 可在执行过程中调用这些插件能力。"
              : "Mounted plugins become Agent Skills the agent can invoke while running the project."}
          </div>
        </>
      )}
    </div>
  );
}
