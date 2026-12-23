"use client";

import { KeyboardEvent, useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  Code2,
  FileText,
  KeyRound,
  Loader2,
  Plus,
  Send,
  Sparkles,
  User,
} from "lucide-react";
import Link from "next/link";
import { useI18n } from "@/i18n/I18nProvider";
import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import type {
  PluginChatEngineInfo,
  PluginChatMessage,
  PluginChatResponse,
  PluginDraft,
  PluginRecord,
  PluginRuntime,
} from "@/types/patrol";

interface PluginChatBuilderProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated?: (plugin: PluginRecord, notice?: string | null) => void;
}

type DraftTab = "skill" | "script" | "env";

function isEngineSelectable(e: PluginChatEngineInfo): boolean {
  return e.configured && e.available;
}

function engineDisplayLabel(e: PluginChatEngineInfo): string {
  return e.label || e.kind;
}

function engineUnavailableReason(e: PluginChatEngineInfo, isZh: boolean): string {
  if (!e.configured && !e.available) {
    return isZh ? "未配置且不可用，请先在「模型」页配置" : "Not configured and unavailable";
  }
  if (!e.configured) {
    return isZh ? "未配置，请先在「模型」页配置" : "Not configured — configure it in Settings";
  }
  if (!e.available) {
    return isZh ? "当前环境不可用" : "Not available in this environment";
  }
  return "";
}

function slugify(name: string): string {
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 60);
}

export function PluginChatBuilder({
  open,
  onOpenChange,
  onCreated,
}: PluginChatBuilderProps) {
  const { locale } = useI18n();
  const isZh = locale === "zh";

  const [engines, setEngines] = useState<PluginChatEngineInfo[]>([]);
  const [enginesLoading, setEnginesLoading] = useState(false);
  const [enginesError, setEnginesError] = useState<string | null>(null);
  const [engine, setEngine] = useState<string>("");

  const [messages, setMessages] = useState<PluginChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);

  const [draft, setDraft] = useState<PluginDraft | null>(null);
  const [envValues, setEnvValues] = useState<Record<string, string>>({});
  const [tab, setTab] = useState<DraftTab>("skill");

  const [creating, setCreating] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const scrollRef = useRef<HTMLDivElement | null>(null);

  const loadEngines = useCallback(async () => {
    setEnginesLoading(true);
    setEnginesError(null);
    try {
      const res = await fetch("/api/plugins/chat/engines", { cache: "no-store" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      const list: PluginChatEngineInfo[] = Array.isArray(data.engines) ? data.engines : [];
      setEngines(list);
      const firstSelectable = list.find(isEngineSelectable);
      setEngine((prev) => {
        if (prev && list.some((e) => e.kind === prev && isEngineSelectable(e))) return prev;
        return firstSelectable ? firstSelectable.kind : "";
      });
    } catch (err) {
      setEnginesError(err instanceof Error ? err.message : String(err));
    } finally {
      setEnginesLoading(false);
    }
  }, []);

  // 打开弹窗时加载引擎并重置会话状态
  useEffect(() => {
    if (!open) return;
    setMessages([]);
    setInput("");
    setDraft(null);
    setEnvValues({});
    setTab("skill");
    setErrorMsg(null);
    setCreating(false);
    setSending(false);
    void loadEngines();
  }, [open, loadEngines]);

  // 新消息 / 草稿更新后滚动到底部
  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, sending]);

  const selectableEngines = engines.filter(isEngineSelectable);
  const selectedEngineInfo = engines.find((e) => e.kind === engine) ?? null;
  const canChat = Boolean(engine) && selectableEngines.some((e) => e.kind === engine) && !sending;

  const updateDraft = (patch: Partial<PluginDraft>) => {
    setDraft((prev) => (prev ? { ...prev, ...patch } : prev));
  };

  const sendMessage = async (textOverride?: string) => {
    const content = (textOverride ?? input).trim();
    if (!content || sending || !canChat) return;
    setErrorMsg(null);
    const nextMessages: PluginChatMessage[] = [...messages, { role: "user", content }];
    setMessages(nextMessages);
    setInput("");
    setSending(true);
    try {
      const res = await fetch("/api/plugins/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          engine,
          messages: nextMessages,
          current_draft: draft,
        }),
      });
      const data = (await res.json().catch(() => ({}))) as Partial<PluginChatResponse> & {
        detail?: string;
      };
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setMessages((prev) => [
        ...prev,
        { role: "assistant", content: data.reply || (isZh ? "（无回复）" : "(no reply)") },
      ]);
      if (data.draft) {
        setDraft(data.draft as PluginDraft);
        setEnvValues((prev) => {
          const next: Record<string, string> = {};
          for (const hint of data.draft?.env_hints ?? []) {
            next[hint.key_name] = prev[hint.key_name] ?? "";
          }
          return next;
        });
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
      // 保留用户消息，便于重试
    } finally {
      setSending(false);
    }
  };

  const handleInputKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void sendMessage();
    }
  };

  const handleCreate = async () => {
    if (!draft || creating) return;
    const name = draft.name.trim();
    if (!name) {
      setErrorMsg(isZh ? "请先填写插件名称" : "Plugin name is required");
      return;
    }
    if (!draft.script_code.trim()) {
      setErrorMsg(isZh ? "脚本源码不能为空" : "Script code cannot be empty");
      return;
    }
    setCreating(true);
    setErrorMsg(null);
    try {
      const slug = draft.slug.trim() || slugify(name);
      const res = await fetch("/api/plugins", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name,
          slug,
          description: draft.description.trim(),
          runtime: draft.runtime,
          plugin_md: draft.plugin_md,
          script_code: draft.script_code,
          timeout_seconds: Math.max(3, Math.min(120, Number(draft.timeout_seconds) || 30)),
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      const created: PluginRecord = data.plugin;

      // 对于用户填写了值的 env_hints，尝试写入插件环境变量
      const hints = draft.env_hints ?? [];
      const missing: string[] = [];
      for (const hint of hints) {
        const value = (envValues[hint.key_name] ?? "").trim();
        if (!value) {
          missing.push(hint.key_name);
          continue;
        }
        try {
          const secRes = await fetch(`/api/plugins/${created.id}/secrets`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              key_name: hint.key_name,
              value,
              is_secret: hint.is_secret,
              description: hint.description,
            }),
          });
          if (!secRes.ok) missing.push(hint.key_name);
        } catch {
          missing.push(hint.key_name);
        }
      }

      let notice: string | null = isZh ? "插件已创建并启用。" : "Plugin created and enabled.";
      if (missing.length > 0) {
        notice = isZh
          ? `插件已创建，但以下环境变量未填写，请在该插件的「环境变量」页补充：${missing.join("、")}`
          : `Plugin created. Please fill these env vars in the plugin's Env Vars tab: ${missing.join(", ")}`;
      }
      onCreated?.(created, notice);
      onOpenChange(false);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setCreating(false);
    }
  };

  const starterPrompts = isZh
    ? [
        "写一个检查 SSL 证书过期时间的 Python Skill",
        "写一个 HTTP 接口健康探针 TS Skill",
        "写一个解析日志错误的 Python Skill",
      ]
    : [
        "Write a Python skill that checks SSL certificate expiry",
        "Write a TypeScript skill that probes HTTP endpoint health",
        "Write a Python skill that parses log errors",
      ];

  const noEngineAvailable = !enginesLoading && selectableEngines.length === 0;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex h-[90vh] max-w-6xl flex-col gap-0 overflow-hidden bg-white p-0">
        <DialogHeader className="space-y-1.5 border-b border-slate-200 px-5 py-4">
          <DialogTitle className="flex items-center gap-2 text-sm font-bold text-[#1d1729]">
            <Sparkles className="h-4 w-4 text-[#2563eb]" />
            {isZh ? "AI 对话新建插件 / Skill" : "AI Plugin / Skill Chat Builder"}
          </DialogTitle>
          <DialogDescription className="text-[11.5px] text-slate-500">
            {isZh
              ? "选择一个已配置的 Agent 引擎，通过多轮对话逐步设计并预览插件，然后一键创建并启用。"
              : "Pick a configured Agent engine, iterate on your plugin design in chat, preview the live draft, then create it in one click."}
          </DialogDescription>

          {/* 引擎选择器 */}
          <div className="flex flex-wrap items-center gap-2 pt-1">
            <Label htmlFor="plugin-chat-engine" className="text-xs font-semibold text-slate-700">
              {isZh ? "Agent 引擎" : "Agent Engine"}
            </Label>
            <Select value={engine} onValueChange={setEngine} disabled={enginesLoading || engines.length === 0}>
              <SelectTrigger id="plugin-chat-engine" className="h-8 w-[260px] bg-white text-xs">
                <SelectValue
                  placeholder={
                    enginesLoading
                      ? isZh
                        ? "正在探测引擎..."
                        : "Probing engines..."
                      : isZh
                        ? "请选择已配置引擎"
                        : "Select a configured engine"
                  }
                />
              </SelectTrigger>
              <SelectContent>
                {engines.map((e) => {
                  const selectable = isEngineSelectable(e);
                  return (
                    <SelectItem
                      key={e.kind}
                      value={e.kind}
                      disabled={!selectable}
                      className={cn("text-xs", !selectable && "text-slate-400")}
                      title={
                        selectable
                          ? `${engineDisplayLabel(e)}${e.model ? ` · ${e.model}` : ""}`
                          : engineUnavailableReason(e, isZh)
                      }
                    >
                      {engineDisplayLabel(e)}
                      {e.model ? ` · ${e.model}` : ""}
                      {!selectable ? ` (${engineUnavailableReason(e, isZh)})` : ""}
                    </SelectItem>
                  );
                })}
              </SelectContent>
            </Select>

            <div className="flex flex-wrap items-center gap-1.5">
              {engines.map((e) => {
                const selectable = isEngineSelectable(e);
                const active = engine === e.kind;
                return (
                  <Badge
                    key={e.kind}
                    variant="outline"
                    title={
                      selectable
                        ? `${engineDisplayLabel(e)}${e.detail ? ` · ${e.detail}` : ""}`
                        : engineUnavailableReason(e, isZh)
                    }
                    className={cn(
                      "gap-1 text-[10.5px] font-medium",
                      selectable
                        ? active
                          ? "border-[#bfdbfe] bg-[#eff6ff] text-[#1d4ed8]"
                          : "border-slate-200 bg-white text-slate-600"
                        : "border-slate-200 bg-slate-50 text-slate-400",
                    )}
                  >
                    <span
                      className={cn(
                        "h-1.5 w-1.5 rounded-full",
                        selectable ? (active ? "bg-[#2563eb]" : "bg-emerald-500") : "bg-slate-300",
                      )}
                    />
                    {engineDisplayLabel(e)}
                    {!selectable && (
                      <span className="text-[10px] text-slate-400">
                        · {isZh ? "未配置" : "not configured"}
                      </span>
                    )}
                  </Badge>
                );
              })}
            </div>

            {enginesError && (
              <span className="text-[11px] text-rose-600">{enginesError}</span>
            )}
            {!enginesError && engines.length > 0 && selectableEngines.length < engines.length && (
              <Link
                href="/settings"
                className="text-[11px] font-medium text-[#2563eb] hover:underline"
              >
                {isZh ? "前往「模型」页配置引擎 →" : "Configure engines in Settings →"}
              </Link>
            )}
          </div>
          {!enginesError && noEngineAvailable && (
            <div className="flex items-center gap-1.5 rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11.5px] text-amber-800">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
              <span>
                {isZh
                  ? "没有已配置且可用的 Agent 引擎，请先到「模型」页完成配置。"
                  : "No configured & available Agent engine. Configure one in the Settings page first."}
              </span>
              <Link href="/settings" className="font-semibold underline">
                {isZh ? "去配置" : "Go"}
              </Link>
            </div>
          )}
          {selectedEngineInfo?.detail && (
            <div className="text-[10.5px] text-slate-400">{selectedEngineInfo.detail}</div>
          )}
        </DialogHeader>

        {errorMsg && (
          <div className="mx-5 mt-3 flex items-center gap-2 rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}

        {/* 2-pane 主体 */}
        <div className="grid min-h-0 flex-1 grid-cols-1 divide-y divide-slate-200 lg:grid-cols-2 lg:divide-x lg:divide-y-0">
          {/* 左：对话 */}
          <div className="flex min-h-0 flex-col">
            <div ref={scrollRef} className="min-h-0 flex-1 space-y-3 overflow-y-auto px-5 py-4">
              {messages.length === 0 && (
                <div className="flex h-full flex-col items-center justify-center text-center">
                  <div className="mb-2 grid h-10 w-10 place-items-center rounded-xl bg-[#eff6ff] text-[#2563eb]">
                    <Bot className="h-5 w-5" />
                  </div>
                  <div className="text-xs font-semibold text-slate-700">
                    {isZh ? "描述你想要的插件 / Skill" : "Describe the plugin / skill you want"}
                  </div>
                  <p className="mt-1 max-w-sm text-[11.5px] leading-relaxed text-slate-500">
                    {isZh
                      ? "AI 会生成 plugin.md、可执行脚本与环境变量建议，并实时展示在右侧预览区，可继续对话迭代修改。"
                      : "AI will draft plugin.md, runnable script code, and suggested env vars in the live preview. Keep chatting to refine."}
                  </p>
                </div>
              )}

              {messages.map((msg, idx) => {
                const isUser = msg.role === "user";
                return (
                  <div
                    key={idx}
                    className={cn("flex gap-2", isUser ? "justify-end" : "justify-start")}
                  >
                    {!isUser && (
                      <div className="mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full bg-[#eff6ff] text-[#2563eb]">
                        <Bot className="h-3.5 w-3.5" />
                      </div>
                    )}
                    <div
                      className={cn(
                        "max-w-[85%] whitespace-pre-wrap break-words rounded-lg px-3 py-2 text-xs leading-relaxed",
                        isUser
                          ? "bg-[#2563eb] text-white"
                          : "border border-slate-200 bg-slate-50 text-slate-700",
                      )}
                    >
                      {msg.content}
                    </div>
                    {isUser && (
                      <div className="mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full bg-slate-100 text-slate-500">
                        <User className="h-3.5 w-3.5" />
                      </div>
                    )}
                  </div>
                );
              })}

              {sending && (
                <div className="flex items-center gap-2 text-[11.5px] text-slate-500">
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-[#2563eb]" />
                  {isZh ? "AI 正在生成插件草稿..." : "AI is drafting the plugin..."}
                </div>
              )}
            </div>

            <Separator />

            <div className="space-y-2 px-5 py-3">
              {/* 快捷提示词 */}
              {messages.length === 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {starterPrompts.map((prompt) => (
                    <button
                      key={prompt}
                      type="button"
                      disabled={!canChat}
                      onClick={() => void sendMessage(prompt)}
                      className="rounded-full border border-[#bfdbfe] bg-[#eff6ff] px-2.5 py-1 text-[10.5px] font-medium text-[#1d4ed8] transition hover:bg-[#dbeafe] disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {prompt}
                    </button>
                  ))}
                </div>
              )}

              <div className="flex items-end gap-2">
                <Textarea
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={handleInputKeyDown}
                  disabled={!canChat && !sending}
                  rows={2}
                  placeholder={
                    engine
                      ? isZh
                        ? "描述需求，例如：增加重试和超时处理，输入用 PLUGIN_INPUT_JSON 里的 url…（Enter 发送，Shift+Enter 换行）"
                        : "Describe changes, e.g. add retries… (Enter to send, Shift+Enter for newline)"
                      : isZh
                        ? "请先选择已配置的 Agent 引擎"
                        : "Select a configured Agent engine first"
                  }
                  className="min-h-[52px] flex-1 resize-none bg-white text-xs leading-relaxed"
                />
                <Button
                  type="button"
                  size="sm"
                  onClick={() => void sendMessage()}
                  disabled={!canChat || !input.trim()}
                  className="h-9 bg-[#2563eb] px-3 text-xs hover:bg-[#1d4ed8]"
                >
                  {sending ? <Loader2 className="animate-spin" /> : <Send />}
                  {isZh ? "发送" : "Send"}
                </Button>
              </div>
            </div>
          </div>

          {/* 右：实时草稿预览 */}
          <div className="flex min-h-0 flex-col bg-slate-50/40">
            <div className="flex items-center justify-between gap-2 border-b border-slate-200 bg-white px-5 py-2.5">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-700">
                <Sparkles className="h-3.5 w-3.5 text-[#2563eb]" />
                {isZh ? "实时草稿预览" : "Live Draft Preview"}
              </div>
              {draft && (
                <Badge
                  variant="secondary"
                  className="rounded bg-[#eff6ff] px-1.5 py-0 text-[10px] font-semibold text-[#1d4ed8]"
                >
                  {draft.runtime === "python" ? "Python" : "TypeScript"} · {draft.slug || "—"}
                </Badge>
              )}
            </div>

            {!draft ? (
              <div className="flex flex-1 flex-col items-center justify-center px-6 text-center text-xs text-slate-400">
                <FileText className="mb-2 h-6 w-6 text-slate-300" />
                {isZh
                  ? "在左侧发送第一条需求后，这里会实时显示 plugin.md、脚本源码与环境变量建议。"
                  : "Send your first message on the left and the plugin.md, script code and env hints will appear here live."}
              </div>
            ) : (
              <div className="flex min-h-0 flex-1 flex-col">
                {/* 基础元信息编辑 */}
                <div className="grid grid-cols-2 gap-2.5 border-b border-slate-200 bg-white px-5 py-3">
                  <div className="space-y-1">
                    <Label htmlFor="draft-name" className="text-[11px] font-semibold text-slate-600">
                      {isZh ? "插件名称" : "Name"}
                    </Label>
                    <Input
                      id="draft-name"
                      value={draft.name}
                      onChange={(e) => updateDraft({ name: e.target.value })}
                      className="h-8 text-xs"
                    />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="draft-slug" className="text-[11px] font-semibold text-slate-600">
                      Slug
                    </Label>
                    <Input
                      id="draft-slug"
                      value={draft.slug}
                      onChange={(e) => updateDraft({ slug: e.target.value })}
                      className="h-8 font-mono text-xs"
                    />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="draft-runtime" className="text-[11px] font-semibold text-slate-600">
                      {isZh ? "运行环境" : "Runtime"}
                    </Label>
                    <Select
                      value={draft.runtime}
                      onValueChange={(v) => updateDraft({ runtime: v as PluginRuntime })}
                    >
                      <SelectTrigger id="draft-runtime" className="h-8 bg-white text-xs">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="python" className="text-xs">
                          Python (main.py)
                        </SelectItem>
                        <SelectItem value="typescript" className="text-xs">
                          TypeScript / Node (main.ts)
                        </SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="draft-desc" className="text-[11px] font-semibold text-slate-600">
                      {isZh ? "简短描述" : "Description"}
                    </Label>
                    <Input
                      id="draft-desc"
                      value={draft.description}
                      onChange={(e) => updateDraft({ description: e.target.value })}
                      className="h-8 text-xs"
                    />
                  </div>
                </div>

                <Tabs
                  value={tab}
                  onValueChange={(v) => setTab(v as DraftTab)}
                  className="flex min-h-0 flex-1 flex-col"
                >
                  <div className="border-b border-slate-200 bg-white px-5 py-2">
                    <TabsList className="h-8 bg-transparent p-0">
                      <TabsTrigger
                        value="skill"
                        className="gap-1.5 px-2.5 py-1.5 text-xs data-[state=active]:bg-[#eff6ff] data-[state=active]:text-[#1d4ed8] data-[state=active]:shadow-none"
                      >
                        <FileText className="h-3.5 w-3.5" />
                        SKILL / plugin.md
                      </TabsTrigger>
                      <TabsTrigger
                        value="script"
                        className="gap-1.5 px-2.5 py-1.5 text-xs data-[state=active]:bg-[#eff6ff] data-[state=active]:text-[#1d4ed8] data-[state=active]:shadow-none"
                      >
                        <Code2 className="h-3.5 w-3.5" />
                        {isZh ? "脚本源码" : "Script"}
                      </TabsTrigger>
                      <TabsTrigger
                        value="env"
                        className="gap-1.5 px-2.5 py-1.5 text-xs data-[state=active]:bg-[#eff6ff] data-[state=active]:text-[#1d4ed8] data-[state=active]:shadow-none"
                      >
                        <KeyRound className="h-3.5 w-3.5" />
                        {isZh ? "建议环境变量" : "Env Hints"} ({draft.env_hints?.length ?? 0})
                      </TabsTrigger>
                    </TabsList>
                  </div>

                  <div className="min-h-0 flex-1 overflow-y-auto px-5 py-3">
                    <TabsContent value="skill" className="mt-0">
                      <Textarea
                        value={draft.plugin_md}
                        onChange={(e) => updateDraft({ plugin_md: e.target.value })}
                        rows={16}
                        spellCheck={false}
                        className="min-h-[300px] bg-white p-3 font-mono text-[11.5px] leading-relaxed"
                      />
                    </TabsContent>

                    <TabsContent value="script" className="mt-0 space-y-2">
                      <div className="font-mono text-[11px] font-semibold text-slate-600">
                        {draft.runtime === "python" ? "main.py" : "main.ts"}
                      </div>
                      <Textarea
                        value={draft.script_code}
                        onChange={(e) => updateDraft({ script_code: e.target.value })}
                        rows={16}
                        spellCheck={false}
                        className="min-h-[300px] bg-white p-3 font-mono text-[11.5px] leading-relaxed"
                      />
                    </TabsContent>

                    <TabsContent value="env" className="mt-0 space-y-2.5">
                      {(!draft.env_hints || draft.env_hints.length === 0) ? (
                        <div className="rounded-md border border-dashed border-slate-200 bg-white py-8 text-center text-[11.5px] text-slate-400">
                          {isZh
                            ? "该插件无需额外环境变量。"
                            : "This plugin does not need extra env vars."}
                        </div>
                      ) : (
                        <>
                          <div className="rounded-md border border-[#bfdbfe] bg-[#eff6ff] px-3 py-2 text-[11px] text-[#1e40af]">
                            {isZh
                              ? "创建时可在这里直接填写变量值；留空的变量创建后请到插件的「环境变量」页补充。"
                              : "Fill values here to save them on create; empty ones can be added later in the plugin's Env Vars tab."}
                          </div>
                          {draft.env_hints.map((hint) => (
                            <div
                              key={hint.key_name}
                              className="space-y-1 rounded-md border border-slate-200 bg-white p-2.5"
                            >
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span className="font-mono text-[11.5px] font-semibold text-slate-700">
                                  {hint.key_name}
                                </span>
                                <Badge
                                  variant="secondary"
                                  className={cn(
                                    "rounded px-1.5 py-0 text-[9.5px] font-semibold",
                                    hint.is_secret
                                      ? "bg-amber-100 text-amber-800"
                                      : "bg-[#eff6ff] text-[#1d4ed8]",
                                  )}
                                >
                                  {hint.is_secret
                                    ? isZh
                                      ? "密文"
                                      : "Secret"
                                    : isZh
                                      ? "明文"
                                      : "Plain"}
                                </Badge>
                              </div>
                              {hint.description && (
                                <div className="text-[11px] text-slate-500">{hint.description}</div>
                              )}
                              <Input
                                type={hint.is_secret ? "password" : "text"}
                                value={envValues[hint.key_name] ?? ""}
                                onChange={(e) =>
                                  setEnvValues((prev) => ({
                                    ...prev,
                                    [hint.key_name]: e.target.value,
                                  }))
                                }
                                placeholder={
                                  isZh
                                    ? "可选：填写变量值（留空则创建后补充）"
                                    : "Optional: value (leave blank to fill later)"
                                }
                                className="h-8 text-xs"
                              />
                            </div>
                          ))}
                        </>
                      )}
                    </TabsContent>
                  </div>
                </Tabs>
              </div>
            )}
          </div>
        </div>

        <DialogFooter className="flex-row items-center justify-between gap-2 border-t border-slate-200 bg-white px-5 py-3 sm:justify-between">
          <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
            {draft && (
              <>
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />
                {isZh ? "草稿已就绪，可直接编辑后创建" : "Draft ready — edit or create"}
              </>
            )}
          </div>
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => onOpenChange(false)}
              disabled={creating}
            >
              {isZh ? "取消" : "Cancel"}
            </Button>
            <Button
              type="button"
              size="sm"
              disabled={!draft || creating}
              onClick={() => void handleCreate()}
              className="bg-[#2563eb] px-4 text-xs hover:bg-[#1d4ed8]"
            >
              {creating ? <Loader2 className="animate-spin" /> : <Plus />}
              {creating
                ? isZh
                  ? "创建中..."
                  : "Creating..."
                : isZh
                  ? "一键创建并启用插件"
                  : "Create Plugin"}
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
