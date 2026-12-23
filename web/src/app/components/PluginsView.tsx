"use client";

import { FormEvent, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Code2,
  FileText,
  KeyRound,
  Play,
  Plus,
  Puzzle,
  Save,
  Sparkles,
  Terminal,
  Trash2,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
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
import { Switch } from "@/components/ui/switch";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { useI18n } from "@/i18n/I18nProvider";
import { PluginChatBuilder } from "./PluginChatBuilder";
import type {
  PluginExecutionResult,
  PluginRecord,
  PluginRuntime,
  RuntimeEnvStatus,
} from "@/types/patrol";

interface PluginsViewProps {
  plugins?: PluginRecord[];
  runtimeEnv?: RuntimeEnvStatus | null;
  initialPlugins?: PluginRecord[];
  initialEnvVars?: RuntimeEnvStatus | null;
  onRefresh?: () => void;
}

type EditorTab = "md" | "code" | "keys" | "test";

export function PluginsView({
  plugins,
  runtimeEnv,
  initialPlugins,
  initialEnvVars,
  onRefresh,
}: PluginsViewProps) {
  const { locale } = useI18n();
  const isZh = locale === "zh";

  const [localPlugins, setLocalPlugins] = useState<PluginRecord[]>(
    initialPlugins ?? plugins ?? [],
  );
  const [localEnv, setLocalEnv] = useState<RuntimeEnvStatus | null>(
    initialEnvVars ?? runtimeEnv ?? null,
  );
  const pluginList = plugins ?? localPlugins;
  const envStatus = runtimeEnv !== undefined ? runtimeEnv : localEnv;

  useEffect(() => {
    if (plugins === undefined && initialPlugins !== undefined) {
      setLocalPlugins(initialPlugins);
    }
  }, [initialPlugins, plugins]);

  useEffect(() => {
    if (runtimeEnv === undefined && initialEnvVars !== undefined) {
      setLocalEnv(initialEnvVars);
    }
  }, [initialEnvVars, runtimeEnv]);

  const refresh = async () => {
    if (onRefresh) {
      onRefresh();
      return;
    }
    try {
      const res = await fetch("/api/plugins", { cache: "no-store" });
      if (!res.ok) return;
      const data = await res.json().catch(() => ({}));
      if (Array.isArray(data.plugins)) setLocalPlugins(data.plugins);
      if (data.runtime_env !== undefined) setLocalEnv(data.runtime_env ?? null);
    } catch {
      // Silently ignore refresh failures; mutations surface their own errors.
    }
  };

  const [selectedId, setSelectedId] = useState<number | null>(pluginList[0]?.id ?? null);
  const [tab, setTab] = useState<EditorTab>("md");
  const [showCreate, setShowCreate] = useState(false);
  const [showChat, setShowChat] = useState(false);

  // 新建插件表单
  const [newName, setNewName] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [newRuntime, setNewRuntime] = useState<PluginRuntime>("python");
  const [creating, setCreating] = useState(false);

  // 编辑状态
  const selected = pluginList.find((p) => p.id === selectedId) ?? pluginList[0] ?? null;
  const [editName, setEditName] = useState("");
  const [editDesc, setEditDesc] = useState("");
  const [editRuntime, setEditRuntime] = useState<PluginRuntime>("python");
  const [editEnabled, setEditEnabled] = useState(true);
  const [editTimeout, setEditTimeout] = useState(30);
  const [editMd, setEditMd] = useState("");
  const [editCode, setEditCode] = useState("");
  const [saving, setSaving] = useState(false);

  // 环境变量表单
  const [secretKey, setSecretKey] = useState("");
  const [secretVal, setSecretVal] = useState("");
  const [secretDesc, setSecretDesc] = useState("");
  const [secretIsSensitive, setSecretIsSensitive] = useState(true);
  const [savingSecret, setSavingSecret] = useState(false);

  // 在线试跑状态
  const [testInputJson, setTestInputJson] = useState('{\n  "url": "https://httpbin.org/status/200"\n}');
  const [runningTest, setRunningTest] = useState(false);
  const [testResult, setTestResult] = useState<PluginExecutionResult | null>(null);

  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const syncKey = selected ? `${selected.id}:${selected.updated_at}` : "none";

  useEffect(() => {
    if (!selected) return;
    setSelectedId(selected.id);
    setEditName(selected.name);
    setEditDesc(selected.description);
    setEditRuntime(selected.runtime);
    setEditEnabled(selected.enabled);
    setEditTimeout(selected.timeout_seconds);
    setEditMd(selected.plugin_md);
    setEditCode(selected.script_code);
    setTestResult(null);
    setErrorMsg(null);
    setNotice(null);
    // 仅在切换插件或后端真正保存更新时同步，防止15秒轮询清空编辑器
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [syncKey]);

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    if (!newName.trim()) return;
    setCreating(true);
    setErrorMsg(null);
    try {
      const res = await fetch("/api/plugins", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: newName.trim(),
          description: newDesc.trim(),
          runtime: newRuntime,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setShowCreate(false);
      setNewName("");
      setNewDesc("");
      setSelectedId(data.plugin.id);
      void refresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setCreating(false);
    }
  };

  const handleSavePlugin = async () => {
    if (!selected) return;
    setSaving(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await fetch(`/api/plugins/${selected.id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: editName,
          description: editDesc,
          runtime: editRuntime,
          enabled: editEnabled,
          timeout_seconds: editTimeout,
          plugin_md: editMd,
          script_code: editCode,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setNotice(isZh ? "插件已保存。" : "Plugin saved.");
      void refresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  const handleDeletePlugin = async (id: number) => {
    setErrorMsg(null);
    try {
      const res = await fetch(`/api/plugins/${id}`, { method: "DELETE" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      if (selectedId === id) setSelectedId(null);
      void refresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const handleAddSecret = async (e: FormEvent) => {
    e.preventDefault();
    if (!selected || !secretKey.trim() || !secretVal.trim()) return;
    setSavingSecret(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await fetch(`/api/plugins/${selected.id}/secrets`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          key_name: secretKey.trim(),
          value: secretVal.trim(),
          is_secret: secretIsSensitive,
          description: secretDesc.trim(),
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setSecretKey("");
      setSecretVal("");
      setSecretDesc("");
      setNotice(isZh ? "环境变量已保存。" : "Environment variable saved.");
      void refresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingSecret(false);
    }
  };

  const handleDeleteSecret = async (keyName: string) => {
    if (!selected) return;
    setErrorMsg(null);
    try {
      const res = await fetch(
        `/api/plugins/${selected.id}/secrets/${encodeURIComponent(keyName)}`,
        { method: "DELETE" },
      );
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      void refresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const handleRunTest = async () => {
    if (!selected) return;
    setRunningTest(true);
    setErrorMsg(null);
    setTestResult(null);
    let parsedInput: Record<string, unknown> = {};
    try {
      parsedInput = testInputJson.trim() ? JSON.parse(testInputJson) : {};
    } catch {
      setErrorMsg(isZh ? "测试输入必须是合法的 JSON 对象" : "Test input must be valid JSON");
      setRunningTest(false);
      return;
    }

    try {
      const res = await fetch(`/api/plugins/${selected.id}/test`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ input_payload: parsedInput }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setTestResult(data.result);
      void refresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setRunningTest(false);
    }
  };

  return (
    <div className="flex h-full flex-col px-5 py-4">
      {/* 顶部栏：运行环境探针 + 新建插件 */}
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-bold text-[#1d1729]">
            {isZh ? "插件管理系统（Plugins）" : "Plugin Management"}
          </h2>
          <div className="mt-1 text-[11px] text-[#6e6580]">
            {isZh
              ? "插件即 Agent Skill：可挂载到项目（创建 / 编辑项目时勾选），由 AI 在值守过程中调用。"
              : "Plugins are Agent Skills: mount them on projects (when creating / editing) for the AI to invoke at runtime."}
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-[#6e6580]">
            <span>{isZh ? "运行环境：" : "Runtimes:"}</span>
            <Badge
              variant={envStatus?.python_available ? "success" : "outline"}
              className={
                envStatus?.python_available
                  ? "font-mono"
                  : "border-transparent bg-rose-50 font-mono text-rose-700 ring-1 ring-inset ring-rose-200"
              }
            >
              Python {envStatus?.python_version || "?"} {envStatus?.python_available ? "✓" : "✗"}
            </Badge>
            <Badge
              variant={envStatus?.typescript_available ? "success" : "warning"}
              className="font-mono"
            >
              TypeScript / Node {envStatus?.typescript_version || "N/A"}{" "}
              {envStatus?.typescript_available ? "✓" : "✗"}
            </Badge>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            onClick={() => setShowChat(true)}
            className="bg-[#2563eb] text-xs hover:bg-[#1d4ed8]"
          >
            <Sparkles className="h-3.5 w-3.5" />
            {isZh ? "AI 对话新建 / AI Builder" : "AI Builder"}
          </Button>
          <Button size="sm" variant="outline" onClick={() => setShowCreate(true)}>
            <Plus className="h-3.5 w-3.5" />
            {isZh ? "新建插件" : "New Plugin"}
          </Button>
        </div>
      </div>

      {errorMsg && (
        <div className="mb-3 flex items-center gap-2 rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      {notice && (
        <div className="mb-3 flex items-center gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-700">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {/* 主体左右分栏 */}
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 lg:grid-cols-12">
        {/* 左侧插件列表 */}
        <Card className="overflow-y-auto lg:col-span-4">
          <div className="border-b border-border bg-[#faf9fc] px-3.5 py-2 text-[11px] font-semibold text-[#6e6580]">
            {isZh
              ? `已安装插件 (${pluginList.length})`
              : `Installed Plugins (${pluginList.length})`}
          </div>
          {pluginList.length === 0 ? (
            <div className="flex flex-col items-center justify-center px-4 py-10 text-center text-xs text-[#8b829c]">
              <Puzzle className="mb-2 h-6 w-6 text-[#93c5fd]" />
              <div>
                {isZh
                  ? "暂无插件（Agent Skill），点击右上角新建"
                  : "No plugins (Agent Skills) yet — create one above"}
              </div>
              <Button
                size="sm"
                onClick={() => setShowChat(true)}
                className="mt-3 bg-[#2563eb] text-xs hover:bg-[#1d4ed8]"
              >
                <Sparkles className="h-3.5 w-3.5" />
                {isZh ? "AI 对话新建插件" : "Create with AI"}
              </Button>
            </div>
          ) : (
            <div className="divide-y divide-[#efedf5]">
              {pluginList.map((p) => {
                const active = selected?.id === p.id;
                return (
                  <div
                    key={p.id}
                    onClick={() => setSelectedId(p.id)}
                    className={`group flex cursor-pointer items-start justify-between gap-2 px-3.5 py-3 transition ${
                      active ? "bg-[#eff6ff]" : "hover:bg-[#faf9fc]"
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        <Badge
                          variant="secondary"
                          className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase ${
                            p.runtime === "python"
                              ? "bg-sky-100 text-sky-800"
                              : "bg-indigo-100 text-indigo-800"
                          }`}
                        >
                          {p.runtime === "python" ? "PY" : "TS"}
                        </Badge>
                        <span className="truncate text-xs font-semibold text-[#1d1729]">
                          {p.name}
                        </span>
                      </div>
                      <div className="mt-1 truncate text-[11px] text-[#6e6580]">
                        {p.description || p.slug}
                      </div>
                      <div className="mt-1.5 flex items-center gap-2 text-[10.5px] text-[#8b829c]">
                        <span>Env: {p.secrets.length}</span>
                        <span>•</span>
                        <span>
                          {p.enabled ? (isZh ? "已启用" : "Enabled") : isZh ? "已停用" : "Disabled"}
                        </span>
                      </div>
                    </div>

                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleDeletePlugin(p.id);
                      }}
                      className="h-7 w-7 text-[#9c94ad] opacity-0 transition hover:bg-rose-50 hover:text-rose-600 group-hover:opacity-100"
                      title={isZh ? "删除插件" : "Delete plugin"}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                );
              })}
            </div>
          )}
        </Card>

        {/* 右侧插件工作台 */}
        <Card className="flex flex-col overflow-hidden lg:col-span-8">
          {!selected ? (
            <div className="flex flex-1 items-center justify-center text-xs text-[#8b829c]">
              {isZh ? "请在左侧选择一个插件" : "Select a plugin on the left"}
            </div>
          ) : (
            <Tabs
              value={tab}
              onValueChange={(v) => setTab(v as EditorTab)}
              className="flex min-h-0 flex-1 flex-col"
            >
              {/* 顶部标签栏 + 保存按钮 */}
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-[#faf9fc] px-3.5 py-2">
                <TabsList className="h-8 bg-transparent p-0">
                  <TabsTrigger
                    value="md"
                    className="gap-1.5 px-2.5 py-1.5 text-xs data-[state=active]:bg-[#eff6ff] data-[state=active]:text-[#1e40af] data-[state=active]:shadow-none"
                  >
                    <FileText className="h-3.5 w-3.5" />
                    plugin.md
                  </TabsTrigger>
                  <TabsTrigger
                    value="code"
                    className="gap-1.5 px-2.5 py-1.5 text-xs data-[state=active]:bg-[#eff6ff] data-[state=active]:text-[#1e40af] data-[state=active]:shadow-none"
                  >
                    <Code2 className="h-3.5 w-3.5" />
                    {isZh ? "脚本与环境" : "Script & Runtime"}
                  </TabsTrigger>
                  <TabsTrigger
                    value="keys"
                    className="gap-1.5 px-2.5 py-1.5 text-xs data-[state=active]:bg-[#eff6ff] data-[state=active]:text-[#1e40af] data-[state=active]:shadow-none"
                  >
                    <KeyRound className="h-3.5 w-3.5" />
                    {isZh ? "环境变量" : "Env Vars"} ({selected.secrets.length})
                  </TabsTrigger>
                  <TabsTrigger
                    value="test"
                    className="gap-1.5 px-2.5 py-1.5 text-xs data-[state=active]:bg-[#eff6ff] data-[state=active]:text-[#1e40af] data-[state=active]:shadow-none"
                  >
                    <Terminal className="h-3.5 w-3.5" />
                    {isZh ? "运行测试" : "Run & Test"}
                  </TabsTrigger>
                </TabsList>

                {(tab === "md" || tab === "code") && (
                  <Button
                    size="sm"
                    disabled={saving}
                    onClick={() => void handleSavePlugin()}
                    className="h-7 px-3 text-xs"
                  >
                    <Save className="h-3.5 w-3.5" />
                    {saving ? (isZh ? "保存中..." : "Saving...") : isZh ? "保存更改" : "Save"}
                  </Button>
                )}
              </div>

              {/* 标签页内容 */}
              <div className="flex-1 overflow-y-auto p-4">
                {/* Tab 1: plugin.md */}
                <TabsContent value="md" className="mt-0 space-y-3">
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    <div className="space-y-1.5">
                      <Label htmlFor="plugin-name" className="text-xs font-semibold text-[#3e3446]">
                        {isZh ? "插件名称" : "Plugin Name"}
                      </Label>
                      <Input
                        id="plugin-name"
                        type="text"
                        value={editName}
                        onChange={(e) => setEditName(e.target.value)}
                        className="h-8 text-xs"
                      />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="plugin-desc" className="text-xs font-semibold text-[#3e3446]">
                        {isZh ? "简短描述" : "Description"}
                      </Label>
                      <Input
                        id="plugin-desc"
                        type="text"
                        value={editDesc}
                        onChange={(e) => setEditDesc(e.target.value)}
                        className="h-8 text-xs"
                      />
                    </div>
                  </div>

                  <div className="space-y-1.5">
                    <Label htmlFor="plugin-md" className="text-xs font-semibold text-[#3e3446]">
                      plugin.md（
                      {isZh ? "插件能力说明、所需 API Keys 与 AI 契约" : "Plugin Spec & AI Contract"}
                      ）
                    </Label>
                    <Textarea
                      id="plugin-md"
                      rows={16}
                      value={editMd}
                      onChange={(e) => setEditMd(e.target.value)}
                      className="bg-[#faf9fc] p-3 font-mono text-xs leading-relaxed focus:bg-white"
                    />
                  </div>
                </TabsContent>

                {/* Tab 2: Python / TS 脚本与运行环境 */}
                <TabsContent value="code" className="mt-0 space-y-3">
                  <div className="flex flex-wrap items-center gap-4 rounded-md border border-border bg-[#faf9fc] px-3.5 py-2.5 text-xs">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-[#3e3446]">
                        {isZh ? "运行环境" : "Runtime"}:
                      </span>
                      <Select
                        value={editRuntime}
                        onValueChange={(v) => setEditRuntime(v as PluginRuntime)}
                      >
                        <SelectTrigger className="h-8 w-[220px] text-xs">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="python">Python (main.py)</SelectItem>
                          <SelectItem value="typescript">TypeScript / Node 22 (main.ts)</SelectItem>
                        </SelectContent>
                      </Select>
                    </div>

                    <div className="flex items-center gap-2">
                      <Label htmlFor="plugin-timeout" className="text-xs font-semibold text-[#3e3446]">
                        {isZh ? "超时(秒)" : "Timeout(s)"}:
                      </Label>
                      <Input
                        id="plugin-timeout"
                        type="number"
                        min={3}
                        max={120}
                        value={editTimeout}
                        onChange={(e) =>
                          setEditTimeout(Math.max(3, Number(e.target.value) || 30))
                        }
                        className="h-8 w-20 text-xs"
                      />
                    </div>

                    <label className="ml-auto inline-flex cursor-pointer items-center gap-1.5 font-medium text-[#3e3446]">
                      <Switch checked={editEnabled} onCheckedChange={setEditEnabled} />
                      {isZh ? "启用插件" : "Enabled"}
                    </label>
                  </div>

                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-mono font-semibold text-[#3e3446]">
                        {editRuntime === "python" ? "main.py" : "main.ts"}
                      </span>
                      <span className="text-[11px] text-[#8b829c]">
                        {isZh
                          ? "通过环境变量读取 API Keys 与 PLUGIN_INPUT_JSON，stdout 输出 JSON"
                          : "Read API Keys & PLUGIN_INPUT_JSON from env; print JSON to stdout"}
                      </span>
                    </div>
                    <Textarea
                      rows={18}
                      value={editCode}
                      onChange={(e) => setEditCode(e.target.value)}
                      spellCheck={false}
                      className="bg-[#faf9fc] p-3 font-mono text-xs leading-relaxed focus:bg-white"
                    />
                  </div>
                </TabsContent>

                {/* Tab 3: 插件专属环境变量管理 */}
                <TabsContent value="keys" className="mt-0 space-y-4">
                  <div className="rounded-md border border-[#bfdbfe] bg-[#eff6ff] px-3.5 py-2.5 text-xs text-[#1e40af]">
                    {isZh
                      ? "在这里管理该插件运行时的专属环境变量（如 API_KEY、BASE_URL 等）。勾选「敏感密文」将自动脱敏展示；执行脚本时仅注入当前插件的变量，绝不泄露主系统密钥。"
                      : "Manage isolated environment variables for this plugin (API_KEY, BASE_URL, etc.). Mark sensitive values as Secret to mask them in the UI."}
                  </div>

                  <form
                    onSubmit={handleAddSecret}
                    className="space-y-2.5 rounded-md border border-border bg-[#faf9fc] p-3.5"
                  >
                    <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-12">
                      <Input
                        type="text"
                        required
                        value={secretKey}
                        onChange={(e) => setSecretKey(e.target.value)}
                        placeholder="ENV_NAME (e.g. TARGET_API_KEY)"
                        className="h-8 font-mono text-xs sm:col-span-4"
                      />
                      <Input
                        type={secretIsSensitive ? "password" : "text"}
                        required
                        value={secretVal}
                        onChange={(e) => setSecretVal(e.target.value)}
                        placeholder={isZh ? "变量值" : "Value"}
                        className="h-8 text-xs sm:col-span-5"
                      />
                      <Input
                        type="text"
                        value={secretDesc}
                        onChange={(e) => setSecretDesc(e.target.value)}
                        placeholder={isZh ? "备注(可选)" : "Note (optional)"}
                        className="h-8 text-xs sm:col-span-3"
                      />
                    </div>
                    <div className="flex items-center justify-between">
                      <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-[#4b4259]">
                        <Switch
                          checked={secretIsSensitive}
                          onCheckedChange={setSecretIsSensitive}
                        />
                        {isZh
                          ? "敏感密文（界面脱敏显示，适合 API Key / Token）"
                          : "Secret (mask value in UI)"}
                      </label>
                      <Button type="submit" size="sm" disabled={savingSecret} className="h-7 px-3 text-xs">
                        {savingSecret ? "..." : isZh ? "保存环境变量" : "Save Env Var"}
                      </Button>
                    </div>
                  </form>

                  <Card className="overflow-hidden">
                    {selected.secrets.length === 0 ? (
                      <div className="py-8 text-center text-xs text-[#8b829c]">
                        {isZh ? "该插件暂未配置环境变量" : "No environment variables configured"}
                      </div>
                    ) : (
                      <Table>
                        <TableHeader>
                          <TableRow className="bg-[#faf9fc] hover:bg-[#faf9fc]">
                            <TableHead className="text-[11px]">
                              {isZh ? "变量名" : "Name"}
                            </TableHead>
                            <TableHead className="text-[11px]">
                              {isZh ? "值" : "Value"}
                            </TableHead>
                            <TableHead className="w-12" />
                          </TableRow>
                        </TableHeader>
                        <TableBody>
                          {selected.secrets.map((sec) => (
                            <TableRow key={sec.id} className="text-xs">
                              <TableCell>
                                <div className="flex items-center gap-2">
                                  <span className="font-mono font-semibold text-[#1d1729]">
                                    {sec.key_name}
                                  </span>
                                  <Badge
                                    variant={sec.is_secret ? "warning" : "secondary"}
                                    className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                                      sec.is_secret
                                        ? ""
                                        : "bg-[#eff6ff] text-[#1e40af]"
                                    }`}
                                  >
                                    {sec.is_secret
                                      ? isZh
                                        ? "密文"
                                        : "Secret"
                                      : isZh
                                        ? "明文"
                                        : "Plain"}
                                  </Badge>
                                </div>
                                {sec.description && (
                                  <div className="text-[11px] text-[#6e6580]">
                                    {sec.description}
                                  </div>
                                )}
                              </TableCell>
                              <TableCell>
                                <code className="inline-block max-w-[240px] truncate rounded bg-[#f4f2f8] px-2 py-0.5 align-middle font-mono text-[11px] text-[#4b4259]">
                                  {sec.masked_value}
                                </code>
                              </TableCell>
                              <TableCell className="text-right">
                                <Button
                                  variant="ghost"
                                  size="icon"
                                  onClick={() => void handleDeleteSecret(sec.key_name)}
                                  className="h-7 w-7 text-[#9c94ad] hover:bg-rose-50 hover:text-rose-600"
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </Button>
                              </TableCell>
                            </TableRow>
                          ))}
                        </TableBody>
                      </Table>
                    )}
                  </Card>
                </TabsContent>

                {/* Tab 4: 沙箱在线试跑 */}
                <TabsContent value="test" className="mt-0 space-y-3.5">
                  <div className="space-y-1.5">
                    <div className="mb-1 flex items-center justify-between text-xs">
                      <Label htmlFor="plugin-test-input" className="font-semibold text-[#3e3446]">
                        PLUGIN_INPUT_JSON（{isZh ? "可选测试入参" : "Optional Test Input"}）
                      </Label>
                      <Button
                        size="sm"
                        disabled={runningTest}
                        onClick={() => void handleRunTest()}
                        className="h-7 px-3 text-xs"
                      >
                        <Play className="h-3.5 w-3.5" />
                        {runningTest
                          ? isZh
                            ? "运行中..."
                            : "Running..."
                          : isZh
                            ? `运行 ${selected.runtime === "python" ? "Python" : "TypeScript"} 插件`
                            : `Run ${selected.runtime === "python" ? "Python" : "TypeScript"} Plugin`}
                      </Button>
                    </div>
                    <Textarea
                      id="plugin-test-input"
                      rows={4}
                      value={testInputJson}
                      onChange={(e) => setTestInputJson(e.target.value)}
                      spellCheck={false}
                      className="bg-[#faf9fc] p-2.5 font-mono text-xs focus:bg-white"
                    />
                  </div>

                  {testResult && (
                    <div className="space-y-3 rounded-md border border-border bg-[#faf9fc] p-3.5 text-xs">
                      <div className="flex flex-wrap items-center gap-3">
                        <Badge
                          variant={testResult.ok ? "success" : "outline"}
                          className={
                            testResult.ok
                              ? "text-[11px] font-bold"
                              : "border-transparent bg-rose-100 text-[11px] font-bold text-rose-800"
                          }
                        >
                          {testResult.ok ? "SUCCESS" : "FAILED"} (exit {testResult.exit_code})
                        </Badge>
                        <span className="font-mono text-[#6e6580]">
                          {testResult.duration_ms} ms
                        </span>
                        <span className="font-mono uppercase text-[#6e6580]">
                          {testResult.runtime}
                        </span>
                      </div>

                      {testResult.parsed_json && (
                        <div>
                          <div className="mb-1 text-[11px] font-semibold text-[#1e40af]">
                            Parsed JSON Output
                          </div>
                          <pre className="overflow-x-auto rounded border border-[#bfdbfe] bg-white p-2.5 font-mono text-[11px] text-[#1d1729]">
                            {JSON.stringify(testResult.parsed_json, null, 2)}
                          </pre>
                        </div>
                      )}

                      {testResult.stdout && (
                        <div>
                          <div className="mb-1 text-[11px] font-semibold text-[#4b4259]">STDOUT</div>
                          <pre className="max-h-48 overflow-auto rounded border border-border bg-white p-2.5 font-mono text-[11px] text-[#1d1729]">
                            {testResult.stdout}
                          </pre>
                        </div>
                      )}

                      {testResult.stderr && (
                        <div>
                          <div className="mb-1 text-[11px] font-semibold text-rose-700">STDERR</div>
                          <pre className="max-h-48 overflow-auto rounded border border-rose-200 bg-rose-50 p-2.5 font-mono text-[11px] text-rose-800">
                            {testResult.stderr}
                          </pre>
                        </div>
                      )}
                    </div>
                  )}
                </TabsContent>
              </div>
            </Tabs>
          )}
        </Card>
      </div>

      <PluginChatBuilder
        open={showChat}
        onOpenChange={setShowChat}
        onCreated={(plugin, createdNotice) => {
          setSelectedId(plugin.id);
          setNotice(
            createdNotice ??
              (isZh ? "插件已创建并启用。" : "Plugin created and enabled."),
          );
          void refresh();
        }}
      />

      {/* 新建插件弹窗 */}
      <Dialog open={showCreate} onOpenChange={setShowCreate}>
        <DialogContent className="max-w-md bg-white">
          <form onSubmit={handleCreate} className="space-y-4">
            <DialogHeader>
              <DialogTitle className="text-sm font-bold text-[#1d1729]">
                {isZh ? "新建自定义插件" : "New Custom Plugin"}
              </DialogTitle>
            </DialogHeader>

            <div className="space-y-1.5">
              <Label htmlFor="new-plugin-name" className="text-xs font-semibold text-[#3e3446]">
                {isZh ? "插件名称" : "Plugin Name"}
              </Label>
              <Input
                id="new-plugin-name"
                type="text"
                required
                autoFocus
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder={isZh ? "例如：Prometheus 告警查询插件" : "e.g. Prometheus Alert Probe"}
                className="h-9 text-xs"
              />
            </div>

            <div className="space-y-1.5">
              <Label className="text-xs font-semibold text-[#3e3446]">
                {isZh ? "脚本语言与运行环境" : "Script Runtime"}
              </Label>
              <Select
                value={newRuntime}
                onValueChange={(v) => setNewRuntime(v as PluginRuntime)}
              >
                <SelectTrigger className="h-9 text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="python">Python (main.py)</SelectItem>
                  <SelectItem value="typescript">TypeScript / Node 22 (main.ts)</SelectItem>
                </SelectContent>
              </Select>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="new-plugin-desc" className="text-xs font-semibold text-[#3e3446]">
                {isZh ? "功能描述（可选）" : "Description (optional)"}
              </Label>
              <Input
                id="new-plugin-desc"
                type="text"
                value={newDesc}
                onChange={(e) => setNewDesc(e.target.value)}
                placeholder={
                  isZh
                    ? "自动生成 plugin.md 与模板脚本"
                    : "Auto-generates plugin.md and starter script"
                }
                className="h-9 text-xs"
              />
            </div>

            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setShowCreate(false)}
              >
                {isZh ? "取消" : "Cancel"}
              </Button>
              <Button type="submit" size="sm" disabled={creating}>
                {creating
                  ? isZh
                    ? "创建中..."
                    : "Creating..."
                  : isZh
                    ? "创建插件"
                    : "Create Plugin"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
