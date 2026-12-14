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
  Terminal,
  Trash2,
  X,
} from "lucide-react";
import { useI18n } from "@/i18n/I18nProvider";
import type {
  PluginExecutionResult,
  PluginRecord,
  PluginRuntime,
  RuntimeEnvStatus,
} from "@/types/patrol";

interface PluginsViewProps {
  plugins: PluginRecord[];
  runtimeEnv: RuntimeEnvStatus | null;
  onRefresh: () => void;
}

type EditorTab = "md" | "code" | "keys" | "test";

export function PluginsView({ plugins, runtimeEnv, onRefresh }: PluginsViewProps) {
  const { locale } = useI18n();
  const isZh = locale === "zh";

  const [selectedId, setSelectedId] = useState<number | null>(plugins[0]?.id ?? null);
  const [tab, setTab] = useState<EditorTab>("md");
  const [showCreate, setShowCreate] = useState(false);

  // 新建插件表单
  const [newName, setNewName] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [newRuntime, setNewRuntime] = useState<PluginRuntime>("python");
  const [creating, setCreating] = useState(false);

  // 编辑状态
  const selected = plugins.find((p) => p.id === selectedId) ?? plugins[0] ?? null;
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
      onRefresh();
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
      onRefresh();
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
      onRefresh();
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
      onRefresh();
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
      onRefresh();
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
      onRefresh();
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
          <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-[#6e6580]">
            <span>{isZh ? "运行环境：" : "Runtimes:"}</span>
            <span
              className={`rounded-full px-2 py-0.5 font-mono font-semibold ${
                runtimeEnv?.python_available
                  ? "bg-emerald-50 text-emerald-700"
                  : "bg-rose-50 text-rose-700"
              }`}
            >
              Python {runtimeEnv?.python_version || "?"} {runtimeEnv?.python_available ? "✓" : "✗"}
            </span>
            <span
              className={`rounded-full px-2 py-0.5 font-mono font-semibold ${
                runtimeEnv?.typescript_available
                  ? "bg-emerald-50 text-emerald-700"
                  : "bg-amber-50 text-amber-700"
              }`}
            >
              TypeScript / Node {runtimeEnv?.typescript_version || "N/A"}{" "}
              {runtimeEnv?.typescript_available ? "✓" : "✗"}
            </span>
          </div>
        </div>

        <button
          type="button"
          onClick={() => setShowCreate(true)}
          className="inline-flex h-8 items-center gap-1.5 rounded-md bg-[#2563eb] px-3.5 text-xs font-semibold text-white shadow-xs hover:bg-[#1d4ed8]"
        >
          <Plus className="h-3.5 w-3.5" />
          {isZh ? "新建插件" : "New Plugin"}
        </button>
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
        <div className="overflow-y-auto rounded-md border border-[#e2dfec] bg-white lg:col-span-4">
          <div className="border-b border-[#e6e4ec] bg-[#faf9fc] px-3.5 py-2 text-[11px] font-semibold text-[#6e6580]">
            {isZh ? `已安装插件 (${plugins.length})` : `Installed Plugins (${plugins.length})`}
          </div>
          {plugins.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-12 text-center text-xs text-[#8b829c]">
              <Puzzle className="mb-2 h-6 w-6 text-[#93c5fd]" />
              {isZh ? "暂无插件，点击右上角新建" : "No plugins yet"}
            </div>
          ) : (
            <div className="divide-y divide-[#efedf5]">
              {plugins.map((p) => {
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
                        <span
                          className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase ${
                            p.runtime === "python"
                              ? "bg-sky-100 text-sky-800"
                              : "bg-indigo-100 text-indigo-800"
                          }`}
                        >
                          {p.runtime === "python" ? "PY" : "TS"}
                        </span>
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
                        <span>{p.enabled ? (isZh ? "已启用" : "Enabled") : isZh ? "已停用" : "Disabled"}</span>
                      </div>
                    </div>

                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleDeletePlugin(p.id);
                      }}
                      className="rounded p-1 text-[#9c94ad] opacity-0 transition hover:bg-rose-50 hover:text-rose-600 group-hover:opacity-100"
                      title={isZh ? "删除插件" : "Delete plugin"}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* 右侧插件工作台 */}
        <div className="flex flex-col overflow-hidden rounded-md border border-[#e2dfec] bg-white lg:col-span-8">
          {!selected ? (
            <div className="flex flex-1 items-center justify-center text-xs text-[#8b829c]">
              {isZh ? "请在左侧选择一个插件" : "Select a plugin on the left"}
            </div>
          ) : (
            <>
              {/* 顶部标签栏 + 保存按钮 */}
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#e6e4ec] bg-[#faf9fc] px-3.5 py-2">
                <div className="inline-flex gap-1">
                  {(
                    [
                      ["md", "plugin.md", FileText],
                      ["code", isZh ? "脚本与环境" : "Script & Runtime", Code2],
                      ["keys", `${isZh ? "环境变量" : "Env Vars"} (${selected.secrets.length})`, KeyRound],
                      ["test", isZh ? "运行测试" : "Run & Test", Terminal],
                    ] as const
                  ).map(([id, label, Icon]) => (
                    <button
                      key={id}
                      type="button"
                      onClick={() => setTab(id)}
                      className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-medium transition ${
                        tab === id
                          ? "bg-[#eff6ff] font-semibold text-[#1e40af] ring-1 ring-[#bfdbfe]"
                          : "text-[#5f5670] hover:bg-white hover:text-[#1d1729]"
                      }`}
                    >
                      <Icon className="h-3.5 w-3.5" />
                      {label}
                    </button>
                  ))}
                </div>

                {(tab === "md" || tab === "code") && (
                  <button
                    type="button"
                    disabled={saving}
                    onClick={() => void handleSavePlugin()}
                    className="inline-flex items-center gap-1.5 rounded-md bg-[#2563eb] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#1d4ed8] disabled:opacity-60"
                  >
                    <Save className="h-3.5 w-3.5" />
                    {saving ? (isZh ? "保存中..." : "Saving...") : isZh ? "保存更改" : "Save"}
                  </button>
                )}
              </div>

              {/* 标签页内容 */}
              <div className="flex-1 overflow-y-auto p-4">
                {/* Tab 1: plugin.md */}
                {tab === "md" && (
                  <div className="space-y-3">
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                      <div>
                        <label className="mb-1 block text-xs font-semibold text-[#3e3446]">
                          {isZh ? "插件名称" : "Plugin Name"}
                        </label>
                        <input
                          type="text"
                          value={editName}
                          onChange={(e) => setEditName(e.target.value)}
                          className="w-full rounded-md border border-[#d9d5e3] px-3 py-1.5 text-xs outline-none focus:border-[#2563eb]"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block text-xs font-semibold text-[#3e3446]">
                          {isZh ? "简短描述" : "Description"}
                        </label>
                        <input
                          type="text"
                          value={editDesc}
                          onChange={(e) => setEditDesc(e.target.value)}
                          className="w-full rounded-md border border-[#d9d5e3] px-3 py-1.5 text-xs outline-none focus:border-[#2563eb]"
                        />
                      </div>
                    </div>

                    <div>
                      <label className="mb-1 block text-xs font-semibold text-[#3e3446]">
                        plugin.md（{isZh ? "插件能力说明、所需 API Keys 与 AI 契约" : "Plugin Spec & AI Contract"}）
                      </label>
                      <textarea
                        rows={16}
                        value={editMd}
                        onChange={(e) => setEditMd(e.target.value)}
                        className="w-full rounded-md border border-[#d9d5e3] bg-[#faf9fc] p-3 font-mono text-xs leading-relaxed text-[#1d1729] outline-none focus:border-[#2563eb] focus:bg-white"
                      />
                    </div>
                  </div>
                )}

                {/* Tab 2: Python / TS 脚本与运行环境 */}
                {tab === "code" && (
                  <div className="space-y-3">
                    <div className="flex flex-wrap items-center gap-4 rounded-md border border-[#e6e4ec] bg-[#faf9fc] px-3.5 py-2.5 text-xs">
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-[#3e3446]">
                          {isZh ? "运行环境" : "Runtime"}:
                        </span>
                        <select
                          value={editRuntime}
                          onChange={(e) => setEditRuntime(e.target.value as PluginRuntime)}
                          className="rounded border border-[#d9d5e3] bg-white px-2 py-1 text-xs font-medium outline-none focus:border-[#2563eb]"
                        >
                          <option value="python">Python (main.py)</option>
                          <option value="typescript">TypeScript / Node 22 (main.ts)</option>
                        </select>
                      </div>

                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-[#3e3446]">
                          {isZh ? "超时(秒)" : "Timeout(s)"}:
                        </span>
                        <input
                          type="number"
                          min={3}
                          max={120}
                          value={editTimeout}
                          onChange={(e) => setEditTimeout(Math.max(3, Number(e.target.value) || 30))}
                          className="w-20 rounded border border-[#d9d5e3] bg-white px-2 py-1 text-xs outline-none focus:border-[#2563eb]"
                        />
                      </div>

                      <label className="ml-auto inline-flex cursor-pointer items-center gap-1.5 font-medium text-[#3e3446]">
                        <input
                          type="checkbox"
                          checked={editEnabled}
                          onChange={(e) => setEditEnabled(e.target.checked)}
                          className="h-3.5 w-3.5 rounded border-[#cfcadd] text-[#2563eb]"
                        />
                        {isZh ? "启用插件" : "Enabled"}
                      </label>
                    </div>

                    <div>
                      <div className="mb-1 flex items-center justify-between text-xs">
                        <span className="font-mono font-semibold text-[#3e3446]">
                          {editRuntime === "python" ? "main.py" : "main.ts"}
                        </span>
                        <span className="text-[11px] text-[#8b829c]">
                          {isZh
                            ? "通过环境变量读取 API Keys 与 PLUGIN_INPUT_JSON，stdout 输出 JSON"
                            : "Read API Keys & PLUGIN_INPUT_JSON from env; print JSON to stdout"}
                        </span>
                      </div>
                      <textarea
                        rows={18}
                        value={editCode}
                        onChange={(e) => setEditCode(e.target.value)}
                        spellCheck={false}
                        className="w-full rounded-md border border-[#d9d5e3] bg-[#faf9fc] p-3 font-mono text-xs leading-relaxed text-[#1d1729] outline-none focus:border-[#2563eb] focus:bg-white"
                      />
                    </div>
                  </div>
                )}

                {/* Tab 3: 插件专属环境变量管理 */}
                {tab === "keys" && (
                  <div className="space-y-4">
                    <div className="rounded-md border border-[#bfdbfe] bg-[#eff6ff] px-3.5 py-2.5 text-xs text-[#1e40af]">
                      {isZh
                        ? "在这里管理该插件运行时的专属环境变量（如 API_KEY、BASE_URL 等）。勾选「敏感密文」将自动脱敏展示；执行脚本时仅注入当前插件的变量，绝不泄露主系统密钥。"
                        : "Manage isolated environment variables for this plugin (API_KEY, BASE_URL, etc.). Mark sensitive values as Secret to mask them in the UI."}
                    </div>

                    <form
                      onSubmit={handleAddSecret}
                      className="space-y-2.5 rounded-md border border-[#e6e4ec] bg-[#faf9fc] p-3.5"
                    >
                      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-12">
                        <input
                          type="text"
                          required
                          value={secretKey}
                          onChange={(e) => setSecretKey(e.target.value)}
                          placeholder="ENV_NAME (e.g. TARGET_API_KEY)"
                          className="rounded-md border border-[#d9d5e3] bg-white px-2.5 py-1.5 font-mono text-xs outline-none focus:border-[#2563eb] sm:col-span-4"
                        />
                        <input
                          type={secretIsSensitive ? "password" : "text"}
                          required
                          value={secretVal}
                          onChange={(e) => setSecretVal(e.target.value)}
                          placeholder={isZh ? "变量值" : "Value"}
                          className="rounded-md border border-[#d9d5e3] bg-white px-2.5 py-1.5 text-xs outline-none focus:border-[#2563eb] sm:col-span-5"
                        />
                        <input
                          type="text"
                          value={secretDesc}
                          onChange={(e) => setSecretDesc(e.target.value)}
                          placeholder={isZh ? "备注(可选)" : "Note (optional)"}
                          className="rounded-md border border-[#d9d5e3] bg-white px-2.5 py-1.5 text-xs outline-none focus:border-[#2563eb] sm:col-span-3"
                        />
                      </div>
                      <div className="flex items-center justify-between">
                        <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-[#4b4259]">
                          <input
                            type="checkbox"
                            checked={secretIsSensitive}
                            onChange={(e) => setSecretIsSensitive(e.target.checked)}
                            className="h-3.5 w-3.5 rounded border-[#cfcadd] text-[#2563eb]"
                          />
                          {isZh ? "敏感密文（界面脱敏显示，适合 API Key / Token）" : "Secret (mask value in UI)"}
                        </label>
                        <button
                          type="submit"
                          disabled={savingSecret}
                          className="rounded-md bg-[#2563eb] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#1d4ed8] disabled:opacity-60"
                        >
                          {savingSecret ? "..." : isZh ? "保存环境变量" : "Save Env Var"}
                        </button>
                      </div>
                    </form>

                    <div className="overflow-hidden rounded-md border border-[#e2dfec]">
                      {selected.secrets.length === 0 ? (
                        <div className="py-8 text-center text-xs text-[#8b829c]">
                          {isZh ? "该插件暂未配置环境变量" : "No environment variables configured"}
                        </div>
                      ) : (
                        <div className="divide-y divide-[#efedf5]">
                          {selected.secrets.map((sec) => (
                            <div
                              key={sec.id}
                              className="flex items-center justify-between gap-3 px-3.5 py-2.5 text-xs"
                            >
                              <div className="min-w-0">
                                <div className="flex items-center gap-2">
                                  <span className="font-mono font-semibold text-[#1d1729]">
                                    {sec.key_name}
                                  </span>
                                  <span
                                    className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                                      sec.is_secret
                                        ? "bg-amber-50 text-amber-700"
                                        : "bg-[#eff6ff] text-[#1e40af]"
                                    }`}
                                  >
                                    {sec.is_secret ? (isZh ? "密文" : "Secret") : isZh ? "明文" : "Plain"}
                                  </span>
                                </div>
                                {sec.description && (
                                  <div className="text-[11px] text-[#6e6580]">{sec.description}</div>
                                )}
                              </div>
                              <div className="flex items-center gap-3">
                                <code className="max-w-[240px] truncate rounded bg-[#f4f2f8] px-2 py-0.5 font-mono text-[11px] text-[#4b4259]">
                                  {sec.masked_value}
                                </code>
                                <button
                                  type="button"
                                  onClick={() => void handleDeleteSecret(sec.key_name)}
                                  className="rounded p-1 text-[#9c94ad] hover:bg-rose-50 hover:text-rose-600"
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </button>
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {/* Tab 4: 沙箱在线试跑 */}
                {tab === "test" && (
                  <div className="space-y-3.5">
                    <div>
                      <div className="mb-1 flex items-center justify-between text-xs">
                        <span className="font-semibold text-[#3e3446]">
                          PLUGIN_INPUT_JSON（{isZh ? "可选测试入参" : "Optional Test Input"}）
                        </span>
                        <button
                          type="button"
                          disabled={runningTest}
                          onClick={() => void handleRunTest()}
                          className="inline-flex items-center gap-1.5 rounded-md bg-[#2563eb] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#1d4ed8] disabled:opacity-60"
                        >
                          <Play className="h-3.5 w-3.5" />
                          {runningTest
                            ? isZh
                              ? "运行中..."
                              : "Running..."
                            : isZh
                              ? `运行 ${selected.runtime === "python" ? "Python" : "TypeScript"} 插件`
                              : `Run ${selected.runtime === "python" ? "Python" : "TypeScript"} Plugin`}
                        </button>
                      </div>
                      <textarea
                        rows={4}
                        value={testInputJson}
                        onChange={(e) => setTestInputJson(e.target.value)}
                        spellCheck={false}
                        className="w-full rounded-md border border-[#d9d5e3] bg-[#faf9fc] p-2.5 font-mono text-xs outline-none focus:border-[#2563eb] focus:bg-white"
                      />
                    </div>

                    {testResult && (
                      <div className="space-y-3 rounded-md border border-[#e2dfec] bg-[#faf9fc] p-3.5 text-xs">
                        <div className="flex flex-wrap items-center gap-3">
                          <span
                            className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
                              testResult.ok
                                ? "bg-emerald-100 text-emerald-800"
                                : "bg-rose-100 text-rose-800"
                            }`}
                          >
                            {testResult.ok ? "SUCCESS" : "FAILED"} (exit {testResult.exit_code})
                          </span>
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
                            <pre className="max-h-48 overflow-auto rounded border border-[#e2dfec] bg-white p-2.5 font-mono text-[11px] text-[#1d1729]">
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
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </div>

      {/* 新建插件弹窗 */}
      {showCreate && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-[#1d1729]/30 p-4"
          onClick={() => setShowCreate(false)}
        >
          <form
            onSubmit={handleCreate}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md space-y-4 rounded-xl border border-[#e2dfec] bg-white p-5 shadow-xl"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-[#1d1729]">
                {isZh ? "新建自定义插件" : "New Custom Plugin"}
              </h3>
              <button
                type="button"
                onClick={() => setShowCreate(false)}
                className="rounded p-1 text-[#6e6580] hover:bg-[#f4f2f8]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-[#3e3446]">
                {isZh ? "插件名称" : "Plugin Name"}
              </label>
              <input
                type="text"
                required
                autoFocus
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder={isZh ? "例如：Prometheus 告警查询插件" : "e.g. Prometheus Alert Probe"}
                className="w-full rounded-md border border-[#d9d5e3] px-3 py-2 text-xs outline-none focus:border-[#2563eb]"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-[#3e3446]">
                {isZh ? "脚本语言与运行环境" : "Script Runtime"}
              </label>
              <select
                value={newRuntime}
                onChange={(e) => setNewRuntime(e.target.value as PluginRuntime)}
                className="w-full rounded-md border border-[#d9d5e3] bg-white px-3 py-2 text-xs outline-none focus:border-[#2563eb]"
              >
                <option value="python">Python (main.py)</option>
                <option value="typescript">TypeScript / Node 22 (main.ts)</option>
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-[#3e3446]">
                {isZh ? "功能描述（可选）" : "Description (optional)"}
              </label>
              <input
                type="text"
                value={newDesc}
                onChange={(e) => setNewDesc(e.target.value)}
                placeholder={isZh ? "自动生成 plugin.md 与模板脚本" : "Auto-generates plugin.md and starter script"}
                className="w-full rounded-md border border-[#d9d5e3] px-3 py-2 text-xs outline-none focus:border-[#2563eb]"
              />
            </div>

            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowCreate(false)}
                className="rounded-md border border-[#d9d5e3] bg-white px-3 py-1.5 text-xs font-medium text-[#3e3446]"
              >
                {isZh ? "取消" : "Cancel"}
              </button>
              <button
                type="submit"
                disabled={creating}
                className="rounded-md bg-[#2563eb] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1d4ed8] disabled:opacity-60"
              >
                {creating ? (isZh ? "创建中..." : "Creating...") : isZh ? "创建插件" : "Create Plugin"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
