"use client";

import { useMemo, useState } from "react";
import {
  AlertCircle,
  Bot,
  CheckCircle2,
  FlaskConical,
  Globe,
  Info,
  KeyRound,
  Loader2,
  Save,
  Sparkles,
  Terminal,
  Trash2,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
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
import { Switch } from "@/components/ui/switch";
import { useI18n } from "@/i18n/I18nProvider";
import type {
  EngineEffectivePreview,
  ModelConfigPublic,
} from "@/types/patrol";

interface ModelSettingsViewProps {
  initialConfig: ModelConfigPublic | null;
}

interface TestResult {
  ok: boolean;
  target: string;
  status_code: number;
  latency_ms: number;
  model: string;
  message: string;
}

const EMPTY_CONFIG: ModelConfigPublic = {
  openai_base_url: "",
  openai_model: "",
  codex_wire_api: "responses",
  has_openai_api_key: false,
  masked_openai_api_key: "",
  anthropic_base_url: "",
  anthropic_model: "",
  reuse_openai_key_for_anthropic: true,
  has_anthropic_auth_token: false,
  masked_anthropic_auth_token: "",
  effective_builtin: { base_url: "", model: "", configured: false },
  effective_codex: { base_url: "", model: "", configured: false, wire_api: "responses" },
  effective_claude_code: { base_url: "", model: "", configured: false },
  updated_at: "",
};

export function ModelSettingsView({ initialConfig }: ModelSettingsViewProps) {
  const { locale } = useI18n();
  const isZh = locale === "zh";

  const [config, setConfig] = useState<ModelConfigPublic>(initialConfig ?? EMPTY_CONFIG);

  const [openaiBaseUrl, setOpenaiBaseUrl] = useState(config.openai_base_url);
  const [openaiApiKey, setOpenaiApiKey] = useState("");
  const [openaiModel, setOpenaiModel] = useState(config.openai_model);
  const [codexWireApi, setCodexWireApi] = useState<"responses" | "chat">(
    config.codex_wire_api,
  );
  const [clearOpenaiKey, setClearOpenaiKey] = useState(false);

  const [anthropicBaseUrl, setAnthropicBaseUrl] = useState(config.anthropic_base_url);
  const [reuseOpenaiKey, setReuseOpenaiKey] = useState(
    config.reuse_openai_key_for_anthropic,
  );
  const [anthropicAuthToken, setAnthropicAuthToken] = useState("");
  const [anthropicModel, setAnthropicModel] = useState(config.anthropic_model);
  const [clearAnthropicToken, setClearAnthropicToken] = useState(false);

  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [savedAt, setSavedAt] = useState<string | null>(null);

  const [testing, setTesting] = useState<"openai" | "anthropic" | null>(null);
  const [testResults, setTestResults] = useState<{
    openai?: TestResult;
    anthropic?: TestResult;
  }>({});

  const loadError = !initialConfig;

  const resetFormFrom = (next: ModelConfigPublic) => {
    setConfig(next);
    setOpenaiBaseUrl(next.openai_base_url);
    setOpenaiApiKey("");
    setOpenaiModel(next.openai_model);
    setCodexWireApi(next.codex_wire_api);
    setClearOpenaiKey(false);
    setAnthropicBaseUrl(next.anthropic_base_url);
    setReuseOpenaiKey(next.reuse_openai_key_for_anthropic);
    setAnthropicAuthToken("");
    setAnthropicModel(next.anthropic_model);
    setClearAnthropicToken(false);
  };

  const handleSave = async () => {
    setSaving(true);
    setSaveError(null);
    setSavedAt(null);
    try {
      const body: Record<string, unknown> = {
        openai_base_url: openaiBaseUrl.trim(),
        openai_model: openaiModel.trim(),
        codex_wire_api: codexWireApi,
        anthropic_base_url: anthropicBaseUrl.trim(),
        anthropic_model: anthropicModel.trim(),
        reuse_openai_key_for_anthropic: reuseOpenaiKey,
      };
      if (openaiApiKey.trim()) body.openai_api_key = openaiApiKey.trim();
      if (anthropicAuthToken.trim()) body.anthropic_auth_token = anthropicAuthToken.trim();
      if (clearOpenaiKey) body.clear_openai_api_key = true;
      if (clearAnthropicToken) body.clear_anthropic_auth_token = true;

      const res = await fetch("/api/settings/model", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        const detail =
          (data && (data.detail || data.message || data.error)) || `HTTP ${res.status}`;
        throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
      }
      const next = (await res.json()) as ModelConfigPublic;
      resetFormFrom(next);
      setSavedAt(new Date().toLocaleTimeString());
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  const handleTest = async (target: "openai" | "anthropic") => {
    setTesting(target);
    setTestResults((prev) => ({ ...prev, [target]: undefined }));
    const body: Record<string, unknown> = { target };
    if (target === "openai") {
      if (openaiBaseUrl.trim()) body.base_url = openaiBaseUrl.trim();
      if (openaiApiKey.trim()) body.api_key = openaiApiKey.trim();
      if (openaiModel.trim()) body.model = openaiModel.trim();
    } else {
      if (anthropicBaseUrl.trim()) body.base_url = anthropicBaseUrl.trim();
      if (reuseOpenaiKey) {
        if (openaiApiKey.trim()) body.api_key = openaiApiKey.trim();
      } else if (anthropicAuthToken.trim()) {
        body.api_key = anthropicAuthToken.trim();
      }
      const modelName = anthropicModel.trim() || openaiModel.trim();
      if (modelName) body.model = modelName;
    }
    try {
      const res = await fetch("/api/settings/model/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = (await res.json().catch(() => null)) as TestResult | null;
      if (!data) {
        setTestResults((prev) => ({
          ...prev,
          [target]: {
            ok: false,
            target,
            status_code: res.status,
            latency_ms: 0,
            model: "",
            message: `HTTP ${res.status}`,
          },
        }));
        return;
      }
      setTestResults((prev) => ({ ...prev, [target]: data }));
    } catch (err) {
      setTestResults((prev) => ({
        ...prev,
        [target]: {
          ok: false,
          target,
          status_code: 0,
          latency_ms: 0,
          model: "",
          message: err instanceof Error ? err.message : String(err),
        },
      }));
    } finally {
      setTesting(null);
    }
  };

  const effectiveEngines = useMemo(
    () => [
      {
        key: "builtin",
        title: "builtin · PydanticAI",
        subtitle: isZh ? "内置巡查分析引擎" : "Built-in patrol analyzer",
        icon: Bot,
        preview: config.effective_builtin,
      },
      {
        key: "codex",
        title: "codex · Codex CLI",
        subtitle: isZh ? "OpenAI Responses / Chat 协议" : "OpenAI Responses / Chat protocol",
        icon: Sparkles,
        preview: config.effective_codex,
      },
      {
        key: "claude_code",
        title: "claude_code · Claude Code CLI",
        subtitle: isZh ? "Anthropic Messages 协议" : "Anthropic Messages protocol",
        icon: Terminal,
        preview: config.effective_claude_code,
      },
    ],
    [config, isZh],
  );

  return (
    <div className="mx-auto w-full max-w-4xl px-5 py-6 pb-28">
      <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-[18px] font-semibold tracking-tight text-slate-900">
            {isZh ? "统一模型配置" : "Unified Model Configuration"}
          </h2>
          <p className="mt-1 text-[12.5px] text-slate-500">
            {isZh
              ? "配置一次 OpenAI 与 Anthropic 端点，自动同步到内置 PydanticAI、Codex CLI 与 Claude Code 三套引擎。"
              : "Configure OpenAI and Anthropic endpoints once and sync them to PydanticAI, Codex CLI, and Claude Code engines."}
          </p>
        </div>
        {config.updated_at && (
          <span className="text-[11px] text-slate-400">
            {isZh ? "上次更新" : "Last updated"} {config.updated_at}
          </span>
        )}
      </div>

      {loadError && (
        <div className="mb-4 flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-[12px] text-amber-800">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>
            {isZh
              ? "未能加载当前模型配置，可直接填写并保存以完成初始化。"
              : "Could not load the current model configuration. Fill in the form and save to initialize it."}
          </span>
        </div>
      )}

      {/* Info banner */}
      <div className="mb-5 flex items-start gap-3 rounded-lg border border-blue-200 bg-blue-50/70 px-4 py-3 text-[12.5px] text-blue-900">
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-[#2563eb]" />
        <div className="space-y-1 leading-relaxed">
          <p>
            {isZh
              ? "为什么需要两个端点？OpenAI 兼容接口（/v1）与 Anthropic 接口（/v1/messages）协议不同，无法共用同一个 Base URL。"
              : "Why two endpoints? OpenAI-compatible APIs (/v1) and Anthropic APIs (/v1/messages) use different protocols and cannot share one Base URL."}
          </p>
          <p>
            <span className="font-semibold">
              {isZh ? "OpenAI 端点" : "OpenAI endpoint"}
            </span>{" "}
            {isZh ? "驱动 " : "drives "}
            <Badge variant="secondary" className="px-1.5 py-0 text-[10.5px]">
              {isZh ? "内置 PydanticAI" : "Built-in PydanticAI"}
            </Badge>{" "}
            +{" "}
            <Badge variant="secondary" className="px-1.5 py-0 text-[10.5px]">
              Codex CLI
            </Badge>
            {isZh ? "；" : "; "}
            <span className="font-semibold">
              {isZh ? "Anthropic 端点" : "Anthropic endpoint"}
            </span>{" "}
            {isZh ? "驱动 " : "drives "}
            <Badge variant="secondary" className="px-1.5 py-0 text-[10.5px]">
              Claude Code (cc) CLI
            </Badge>
            {isZh ? "。" : "."}
          </p>
        </div>
      </div>

      <div className="space-y-5">
        {/* Card 1: OpenAI */}
        <Card className="border-slate-200 bg-white">
          <CardHeader className="pb-3">
            <div className="flex items-center gap-2">
              <Globe className="h-4 w-4 text-[#2563eb]" />
              <CardTitle className="text-[15px]">
                {isZh
                  ? "OpenAI 兼容端点（内置 PydanticAI + Codex）"
                  : "OpenAI-Compatible Endpoint (Built-in PydanticAI + Codex)"}
              </CardTitle>
            </div>
            <CardDescription className="text-[12px]">
              {isZh
                ? "内置引擎与 Codex CLI 共用此端点与 API Key。"
                : "Both the built-in engine and Codex CLI use this endpoint and API key."}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="openai-base-url" className="text-[12.5px]">
                Base URL
              </Label>
              <Input
                id="openai-base-url"
                value={openaiBaseUrl}
                onChange={(e) => setOpenaiBaseUrl(e.target.value)}
                placeholder="https://api.deepseek.com/v1"
                spellCheck={false}
                autoComplete="off"
              />
            </div>

            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <Label htmlFor="openai-api-key" className="text-[12.5px]">
                  API Key
                </Label>
                {config.has_openai_api_key && !clearOpenaiKey && (
                  <div className="flex items-center gap-2">
                    <Badge variant="success" className="gap-1 px-2 py-0 text-[10.5px]">
                      <KeyRound className="h-3 w-3" />
                      {config.masked_openai_api_key ||
                        (isZh ? "已配置" : "Configured")}
                    </Badge>
                    <button
                      type="button"
                      onClick={() => {
                        setClearOpenaiKey(true);
                        setOpenaiApiKey("");
                      }}
                      className="inline-flex items-center gap-0.5 text-[11px] text-slate-400 transition hover:text-rose-600"
                      title={isZh ? "保存时清除密钥" : "Clear on save"}
                    >
                      <Trash2 className="h-3 w-3" />
                      {isZh ? "清除" : "Clear"}
                    </button>
                  </div>
                )}
                {clearOpenaiKey && (
                  <Badge variant="warning" className="px-2 py-0 text-[10.5px]">
                    {isZh ? "保存后将清除" : "Will be cleared on save"}
                  </Badge>
                )}
              </div>
              <Input
                id="openai-api-key"
                type="password"
                value={openaiApiKey}
                onChange={(e) => {
                  setOpenaiApiKey(e.target.value);
                  if (e.target.value) setClearOpenaiKey(false);
                }}
                placeholder={
                  isZh
                    ? "留空保持当前密钥 / Leave blank to keep existing"
                    : "Leave blank to keep existing"
                }
                autoComplete="new-password"
              />
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="openai-model" className="text-[12.5px]">
                  {isZh ? "模型名称" : "Model"}
                </Label>
                <Input
                  id="openai-model"
                  value={openaiModel}
                  onChange={(e) => setOpenaiModel(e.target.value)}
                  placeholder="deepseek-flash / gpt-4o-mini"
                  spellCheck={false}
                  autoComplete="off"
                />
              </div>

              <div className="space-y-1.5">
                <Label className="text-[12.5px]">Codex Wire API</Label>
                <Select
                  value={codexWireApi}
                  onValueChange={(v) => setCodexWireApi(v === "chat" ? "chat" : "responses")}
                >
                  <SelectTrigger id="openai-wire-api">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="responses">
                      {isZh
                        ? "responses（推荐，支持前缀缓存）"
                        : "responses (recommended, prompt caching)"}
                    </SelectItem>
                    <SelectItem value="chat">
                      {isZh ? "chat（标准 Chat Completions）" : "chat (Chat Completions)"}
                    </SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>

            <Separator />

            <div className="flex flex-wrap items-center gap-3">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => void handleTest("openai")}
                disabled={testing !== null}
                className="h-8 border-slate-200 text-[12px]"
              >
                {testing === "openai" ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <FlaskConical className="h-3.5 w-3.5" />
                )}
                {isZh ? "测试 OpenAI 连通性" : "Test OpenAI Connectivity"}
              </Button>
              {testResults.openai && <TestResultInline result={testResults.openai} isZh={isZh} />}
            </div>
          </CardContent>
        </Card>

        {/* Card 2: Anthropic */}
        <Card className="border-slate-200 bg-white">
          <CardHeader className="pb-3">
            <div className="flex items-center gap-2">
              <Terminal className="h-4 w-4 text-[#2563eb]" />
              <CardTitle className="text-[15px]">
                {isZh
                  ? "Anthropic 兼容端点（Claude Code / cc）"
                  : "Anthropic-Compatible Endpoint (Claude Code / cc)"}
              </CardTitle>
            </div>
            <CardDescription className="text-[12px]">
              {isZh
                ? "Claude Code CLI 使用 Anthropic /v1/messages 协议，需要单独的 Base URL。"
                : "Claude Code CLI speaks the Anthropic /v1/messages protocol and needs its own Base URL."}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="anthropic-base-url" className="text-[12.5px]">
                Base URL
              </Label>
              <Input
                id="anthropic-base-url"
                value={anthropicBaseUrl}
                onChange={(e) => setAnthropicBaseUrl(e.target.value)}
                placeholder="https://api.deepseek.com/anthropic"
                spellCheck={false}
                autoComplete="off"
              />
            </div>

            <div className="flex items-center justify-between rounded-md border border-slate-200 bg-slate-50/60 px-3 py-2.5">
              <div className="space-y-0.5">
                <Label htmlFor="reuse-openai-key" className="text-[12.5px]">
                  {isZh ? "复用 OpenAI API Key" : "Reuse OpenAI API Key"}
                </Label>
                <p className="text-[11px] text-slate-500">
                  {isZh
                    ? "开启后 Claude Code 直接使用上方 OpenAI 端点的 API Key。"
                    : "When enabled, Claude Code uses the OpenAI API key above."}
                </p>
              </div>
              <Switch
                id="reuse-openai-key"
                checked={reuseOpenaiKey}
                onCheckedChange={(checked) => {
                  setReuseOpenaiKey(checked);
                  if (checked) {
                    setClearAnthropicToken(false);
                  }
                }}
              />
            </div>

            {!reuseOpenaiKey && (
              <div className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <Label htmlFor="anthropic-auth-token" className="text-[12.5px]">
                    Anthropic Auth Token
                  </Label>
                  {config.has_anthropic_auth_token && !clearAnthropicToken && (
                    <div className="flex items-center gap-2">
                      <Badge variant="success" className="gap-1 px-2 py-0 text-[10.5px]">
                        <KeyRound className="h-3 w-3" />
                        {config.masked_anthropic_auth_token ||
                          (isZh ? "已配置" : "Configured")}
                      </Badge>
                      <button
                        type="button"
                        onClick={() => {
                          setClearAnthropicToken(true);
                          setAnthropicAuthToken("");
                        }}
                        className="inline-flex items-center gap-0.5 text-[11px] text-slate-400 transition hover:text-rose-600"
                        title={isZh ? "保存时清除令牌" : "Clear on save"}
                      >
                        <Trash2 className="h-3 w-3" />
                        {isZh ? "清除" : "Clear"}
                      </button>
                    </div>
                  )}
                  {clearAnthropicToken && (
                    <Badge variant="warning" className="px-2 py-0 text-[10.5px]">
                      {isZh ? "保存后将清除" : "Will be cleared on save"}
                    </Badge>
                  )}
                </div>
                <Input
                  id="anthropic-auth-token"
                  type="password"
                  value={anthropicAuthToken}
                  onChange={(e) => {
                    setAnthropicAuthToken(e.target.value);
                    if (e.target.value) setClearAnthropicToken(false);
                  }}
                  placeholder={
                    isZh
                      ? "留空保持当前令牌 / Leave blank to keep existing"
                      : "Leave blank to keep existing"
                  }
                  autoComplete="new-password"
                />
              </div>
            )}

            <div className="space-y-1.5">
              <Label htmlFor="anthropic-model" className="text-[12.5px]">
                {isZh ? "Anthropic 模型名称" : "Anthropic Model"}
              </Label>
              <Input
                id="anthropic-model"
                value={anthropicModel}
                onChange={(e) => setAnthropicModel(e.target.value)}
                placeholder={
                  isZh
                    ? "留空自动复用主模型名 / Leave blank to reuse primary model"
                    : "Leave blank to reuse primary model"
                }
                spellCheck={false}
                autoComplete="off"
              />
            </div>

            <Separator />

            <div className="flex flex-wrap items-center gap-3">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => void handleTest("anthropic")}
                disabled={testing !== null}
                className="h-8 border-slate-200 text-[12px]"
              >
                {testing === "anthropic" ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <FlaskConical className="h-3.5 w-3.5" />
                )}
                {isZh ? "测试 Anthropic 连通性" : "Test Anthropic Connectivity"}
              </Button>
              {testResults.anthropic && (
                <TestResultInline result={testResults.anthropic} isZh={isZh} />
              )}
            </div>
          </CardContent>
        </Card>

        {/* Card 3: Sync preview */}
        <Card className="border-slate-200 bg-white">
          <CardHeader className="pb-3">
            <div className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-[#2563eb]" />
              <CardTitle className="text-[15px]">
                {isZh ? "三引擎生效预览" : "Engine Effective Preview"}
              </CardTitle>
            </div>
            <CardDescription className="text-[12px]">
              {isZh
                ? "以下为已保存配置解析后，三个引擎实际生效的参数。"
                : "Resolved parameters currently in effect for each engine (saved configuration)."}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="grid gap-3 md:grid-cols-3">
              {effectiveEngines.map((engine) => (
                <EnginePreviewCard
                  key={engine.key}
                  title={engine.title}
                  subtitle={engine.subtitle}
                  icon={engine.icon}
                  preview={engine.preview}
                  isZh={isZh}
                />
              ))}
            </div>
          </CardContent>
        </Card>
      </div>

      {saveError && (
        <div className="mt-4 flex items-start gap-2 rounded-md border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-[12px] text-rose-700">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span className="break-all">{saveError}</span>
        </div>
      )}

      {savedAt && !saveError && (
        <div className="mt-4 flex items-center gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-[12px] text-emerald-700">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>
            {isZh
              ? `已保存并同步到内置 PydanticAI、Codex 与 Claude Code（${savedAt}）`
              : `Saved and synced to PydanticAI, Codex, and Claude Code (${savedAt})`}
          </span>
        </div>
      )}

      {/* Sticky save bar */}
      <div className="sticky bottom-0 mt-6 -mx-5 border-t border-slate-200 bg-white/95 px-5 py-3 backdrop-blur">
        <div className="flex items-center justify-between gap-3">
          <span className="text-[11.5px] text-slate-500">
            {isZh
              ? "保存后将自动写入三套引擎配置。"
              : "Saving writes configuration for all three engines."}
          </span>
          <Button
            type="button"
            onClick={() => void handleSave()}
            disabled={saving}
            className="h-9 bg-[#2563eb] px-4 text-[12.5px] font-semibold hover:bg-[#1d4ed8]"
          >
            {saving ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Save className="h-4 w-4" />
            )}
            {isZh ? "保存并同步到全部引擎" : "Save & Sync All Engines"}
          </Button>
        </div>
      </div>
    </div>
  );
}

function TestResultInline({ result, isZh }: { result: TestResult; isZh: boolean }) {
  return (
    <span
      className={
        result.ok
          ? "inline-flex items-center gap-1.5 text-[11.5px] font-medium text-emerald-700"
          : "inline-flex items-center gap-1.5 text-[11.5px] font-medium text-rose-600"
      }
    >
      {result.ok ? (
        <CheckCircle2 className="h-3.5 w-3.5" />
      ) : (
        <AlertCircle className="h-3.5 w-3.5" />
      )}
      <span>
        {result.ok ? (isZh ? "连通成功" : "Connected") : isZh ? "连通失败" : "Failed"}
        {result.status_code ? ` · HTTP ${result.status_code}` : ""}
        {result.latency_ms ? ` · ${result.latency_ms}ms` : ""}
        {result.message ? ` · ${result.message}` : ""}
      </span>
    </span>
  );
}

function EnginePreviewCard({
  title,
  subtitle,
  icon: Icon,
  preview,
  isZh,
}: {
  title: string;
  subtitle: string;
  icon: typeof Bot;
  preview: EngineEffectivePreview;
  isZh: boolean;
}) {
  return (
    <div className="rounded-lg border border-slate-200 bg-slate-50/50 p-3">
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <Icon className="h-3.5 w-3.5 text-[#2563eb]" />
          <span className="text-[12px] font-semibold text-slate-900">{title}</span>
        </div>
        <Badge
          variant={preview.configured ? "success" : "warning"}
          className="shrink-0 px-2 py-0 text-[10px]"
        >
          {preview.configured
            ? isZh
              ? "已配置"
              : "Configured"
            : isZh
              ? "未配置"
              : "Not configured"}
        </Badge>
      </div>
      <p className="mt-0.5 text-[10.5px] text-slate-500">{subtitle}</p>
      <div className="mt-2.5 space-y-1 text-[11px]">
        <div className="flex items-baseline gap-1.5">
          <span className="shrink-0 text-slate-400">Base URL</span>
          <span className="min-w-0 truncate font-mono text-slate-700" title={preview.base_url}>
            {preview.base_url || "—"}
          </span>
        </div>
        <div className="flex items-baseline gap-1.5">
          <span className="shrink-0 text-slate-400">{isZh ? "模型" : "Model"}</span>
          <span className="min-w-0 truncate font-mono text-slate-700" title={preview.model}>
            {preview.model || "—"}
          </span>
        </div>
        {preview.wire_api && (
          <div className="flex items-baseline gap-1.5">
            <span className="shrink-0 text-slate-400">Wire API</span>
            <span className="font-mono text-slate-700">{preview.wire_api}</span>
          </div>
        )}
      </div>
    </div>
  );
}
