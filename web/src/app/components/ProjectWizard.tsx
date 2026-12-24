"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Bell,
  BookOpen,
  Check,
  CheckCircle2,
  Clock,
  Copy,
  Cpu,
  KeyRound,
  Loader2,
  Play,
  Puzzle,
  Radio,
  RotateCw,
  Save,
  Send,
  Sparkles,
  Webhook,
} from "lucide-react";
import { useI18n } from "@/i18n/I18nProvider";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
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
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { EngineSelector } from "./EngineSelector";
import { KnowledgeMountPicker } from "./KnowledgeMountPicker";
import { PluginMountPicker } from "./PluginMountPicker";
import type {
  EngineInfo,
  ExecutionMode,
  NotificationConfig,
  ProjectPlan,
  ProjectRecord,
  RunnerRecord,
  RuntimeEngine,
} from "@/types/patrol";

interface StandbyInvokeResult {
  ok: boolean;
  project_id: number;
  engine_used: string;
  summary: string;
  output: string;
  duration_ms: number;
  [key: string]: unknown;
}

interface ProjectWizardProps {
  project: ProjectRecord;
  runners: RunnerRecord[];
  onProjectUpdated: (project: ProjectRecord, activated?: boolean) => void;
  onRunNow?: () => void;
}

export function ProjectWizard({
  project,
  runners,
  onProjectUpdated,
  onRunNow,
}: ProjectWizardProps) {
  const { locale } = useI18n();
  const isZh = locale === "zh";

  const [name, setName] = useState(project.name || "");
  const [goal, setGoal] = useState(project.goal || "");
  const [savingBasic, setSavingBasic] = useState(false);
  const [basicNotice, setBasicNotice] = useState<string | null>(null);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [plan, setPlan] = useState<ProjectPlan | null>(project.plan);
  const [notification, setNotification] = useState<NotificationConfig>(project.notification);
  const [runnerId, setRunnerId] = useState<number | null>(project.runner_id ?? null);
  const [knowledgeMounts, setKnowledgeMounts] = useState<string[]>(project.knowledge_mounts ?? []);
  const [savingMounts, setSavingMounts] = useState(false);
  const [mountNotice, setMountNotice] = useState<string | null>(null);
  const [pluginMounts, setPluginMounts] = useState<number[]>(project.plugin_mounts ?? []);
  const [savingPluginMounts, setSavingPluginMounts] = useState(false);
  const [pluginMountNotice, setPluginMountNotice] = useState<string | null>(null);
  const [engines, setEngines] = useState<EngineInfo[]>([]);
  const [runtimeEngine, setRuntimeEngine] = useState<RuntimeEngine>(
    project.runtime_engine ?? "builtin",
  );
  const [savingEngine, setSavingEngine] = useState(false);
  const [engineNotice, setEngineNotice] = useState<string | null>(null);
  const [executionMode, setExecutionMode] = useState<ExecutionMode>(
    project.execution_mode ?? "patrol",
  );
  const [savingMode, setSavingMode] = useState(false);
  const [modeNotice, setModeNotice] = useState<string | null>(null);
  const [standbyKey, setStandbyKey] = useState<string | null>(null);
  const [rotatingKey, setRotatingKey] = useState(false);
  const [keyNotice, setKeyNotice] = useState<string | null>(null);
  const [invokeInput, setInvokeInput] = useState("");
  const [invoking, setInvoking] = useState(false);
  const [invokeError, setInvokeError] = useState<string | null>(null);
  const [invokeResult, setInvokeResult] = useState<StandbyInvokeResult | null>(null);
  const [copiedField, setCopiedField] = useState<string | null>(null);
  const [activeStep, setActiveStep] = useState<1 | 2 | 3>(
    project.plan ? 3 : project.intake_questions.length > 0 ? 2 : 1,
  );
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const syncKey = `${project.id}:${project.updated_at}`;
  // 仅保存知识挂载/引擎时更新了 updated_at，跳过同步以免重置用户正在编辑的表单内容
  const skipSyncKeyRef = useRef<string | null>(null);

  useEffect(() => {
    if (skipSyncKeyRef.current === syncKey) {
      skipSyncKeyRef.current = null;
      return;
    }
    setName(project.name || "");
    setGoal(project.goal || "");
    setBasicNotice(null);
    const nextAnswers: Record<string, string> = {};
    for (const q of project.intake_questions) {
      const existing = project.intake_answers?.[q.key];
      nextAnswers[q.key] =
        existing !== undefined && existing !== null ? String(existing) : q.default || "";
    }
    setAnswers(nextAnswers);
    setPlan(project.plan);
    setNotification(project.notification);
    setRunnerId(project.runner_id ?? null);
    setKnowledgeMounts(project.knowledge_mounts ?? []);
    setPluginMounts(project.plugin_mounts ?? []);
    setRuntimeEngine(project.runtime_engine ?? "builtin");
    setExecutionMode(project.execution_mode ?? "patrol");
    setMountNotice(null);
    setPluginMountNotice(null);
    setEngineNotice(null);
    setActiveStep(project.plan ? 3 : project.intake_questions.length > 0 ? 2 : 1);
    setErrorMsg(null);
    setNotice(null);
    // 仅在切换项目或后端项目真正更新(updated_at变化)时同步，避免轮询清空用户输入
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [syncKey]);

  // 新建守候项目后，从 sessionStorage 读取一次性明文 Key 并立即移除
  useEffect(() => {
    if (typeof window === "undefined") return;
    const storageKey = `inno_scout_standby_key_${project.id}`;
    try {
      const stored = window.sessionStorage.getItem(storageKey);
      if (stored) {
        setStandbyKey(stored);
        window.sessionStorage.removeItem(storageKey);
      }
    } catch {
      // sessionStorage 不可用时忽略
    }
  }, [project.id]);

  const handleCopy = async (field: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedField(field);
      window.setTimeout(() => {
        setCopiedField((prev) => (prev === field ? null : prev));
      }, 1800);
    } catch {
      // 剪贴板不可用时忽略
    }
  };

  const handleSaveBasicInfo = async () => {
    const trimmedName = name.trim();
    if (!trimmedName || savingBasic) return;
    setSavingBasic(true);
    setErrorMsg(null);
    setBasicNotice(null);
    try {
      const res = await fetch(`/api/projects/${project.id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: trimmedName,
          goal: goal.trim(),
          execution_mode: executionMode,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      const updated: ProjectRecord = data.project;
      skipSyncKeyRef.current = `${updated.id}:${updated.updated_at}`;
      setName(updated.name || trimmedName);
      setGoal(updated.goal || "");
      onProjectUpdated(updated, false);
      setBasicNotice(
        isZh
          ? "基本信息与 Agent 核心指令已保存，立即生效。"
          : "Basic info & Agent soul instructions saved.",
      );
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingBasic(false);
    }
  };

  const handleChangeExecutionMode = async (mode: ExecutionMode) => {
    if (mode === executionMode || savingMode) return;
    setSavingMode(true);
    setErrorMsg(null);
    setModeNotice(null);
    try {
      const res = await fetch(`/api/projects/${project.id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ execution_mode: mode }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      const updated: ProjectRecord = data.project;
      skipSyncKeyRef.current = `${updated.id}:${updated.updated_at}`;
      setExecutionMode(updated.execution_mode ?? mode);
      if (data.standby_api_key) {
        setStandbyKey(String(data.standby_api_key));
        setKeyNotice(null);
      }
      onProjectUpdated(updated, false);
      setModeNotice(
        mode === "standby"
          ? isZh
            ? "已切换为守候模式，并分配专属 API 端点与调用 Key。"
            : "Switched to Standby mode with a dedicated API endpoint and key."
          : isZh
            ? "已切换为巡查模式。"
            : "Switched to Patrol mode.",
      );
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingMode(false);
    }
  };

  const handleRotateStandbyKey = async () => {
    setRotatingKey(true);
    setErrorMsg(null);
    setKeyNotice(null);
    try {
      const res = await fetch(`/api/projects/${project.id}/standby-key/rotate`, {
        method: "POST",
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      const updated: ProjectRecord = data.project;
      skipSyncKeyRef.current = `${updated.id}:${updated.updated_at}`;
      if (data.standby_api_key) setStandbyKey(String(data.standby_api_key));
      if (updated) onProjectUpdated(updated, false);
      setKeyNotice(
        isZh
          ? "已重新生成调用 Key，旧 Key 已失效。请立即复制保存。"
          : "New key generated. The previous key is no longer valid — copy it now.",
      );
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setRotatingKey(false);
    }
  };

  const handleTestInvoke = async () => {
    if (!invokeInput.trim() || invoking) return;
    setInvoking(true);
    setInvokeError(null);
    setInvokeResult(null);
    try {
      const res = await fetch(`/api/projects/${project.id}/invoke`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ input: invokeInput.trim() }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setInvokeResult(data as StandbyInvokeResult);
    } catch (err) {
      setInvokeError(err instanceof Error ? err.message : String(err));
    } finally {
      setInvoking(false);
    }
  };

  useEffect(() => {
    let cancelled = false;
    const loadEngines = async () => {
      try {
        const res = await fetch("/api/engines", { cache: "no-store" });
        if (!res.ok) return;
        const data = await res.json();
        if (!cancelled) setEngines(data.engines || []);
      } catch {
        // 引擎探测失败时保留默认选项
      }
    };
    void loadEngines();
    return () => {
      cancelled = true;
    };
  }, []);

  const mountsDirty =
    JSON.stringify(knowledgeMounts) !== JSON.stringify(project.knowledge_mounts ?? []);
  const pluginMountsDirty =
    JSON.stringify(pluginMounts) !== JSON.stringify(project.plugin_mounts ?? []);
  const engineDirty = runtimeEngine !== (project.runtime_engine ?? "builtin");

  const handleSaveEngine = async () => {
    setSavingEngine(true);
    setErrorMsg(null);
    setEngineNotice(null);
    try {
      const res = await fetch(`/api/projects/${project.id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ runtime_engine: runtimeEngine }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      const updated: ProjectRecord = data.project;
      skipSyncKeyRef.current = `${updated.id}:${updated.updated_at}`;
      onProjectUpdated(updated, false);
      setEngineNotice(isZh ? "执行引擎已保存。" : "Execution engine saved.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingEngine(false);
    }
  };

  const handleSaveMounts = async () => {
    setSavingMounts(true);
    setErrorMsg(null);
    setMountNotice(null);
    try {
      const res = await fetch(`/api/projects/${project.id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ knowledge_mounts: knowledgeMounts }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      const updated: ProjectRecord = data.project;
      skipSyncKeyRef.current = `${updated.id}:${updated.updated_at}`;
      onProjectUpdated(updated, false);
      setMountNotice(isZh ? "知识挂载已保存。" : "Knowledge mounts saved.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingMounts(false);
    }
  };

  const handleSavePluginMounts = async () => {
    setSavingPluginMounts(true);
    setErrorMsg(null);
    setPluginMountNotice(null);
    try {
      const res = await fetch(`/api/projects/${project.id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ plugin_mounts: pluginMounts }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      const updated: ProjectRecord = data.project;
      skipSyncKeyRef.current = `${updated.id}:${updated.updated_at}`;
      onProjectUpdated(updated, false);
      setPluginMountNotice(isZh ? "插件技能挂载已保存。" : "Plugin skill mounts saved.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingPluginMounts(false);
    }
  };

  const handleGenerateIntake = async (e: FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await fetch(`/api/projects/${project.id}/intake`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ goal }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      onProjectUpdated(data.project);
      setActiveStep(2);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  };

  const handleGeneratePlan = async (e: FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await fetch(`/api/projects/${project.id}/plan`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ answers }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      onProjectUpdated(data.project);
      setActiveStep(3);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  };

  const handleSavePlan = async (andActivate: boolean) => {
    if (!plan) return;
    setLoading(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const saveRes = await fetch(`/api/projects/${project.id}/plan`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          plan,
          notification,
          runner_id: runnerId,
          update_runner: true,
        }),
      });
      const saveData = await saveRes.json().catch(() => ({}));
      if (!saveRes.ok) throw new Error(saveData.detail || `HTTP ${saveRes.status}`);

      if (andActivate) {
        const actRes = await fetch(`/api/projects/${project.id}/activate`, {
          method: "POST",
        });
        const actData = await actRes.json().catch(() => ({}));
        if (!actRes.ok) throw new Error(actData.detail || `HTTP ${actRes.status}`);
        onProjectUpdated(actData.project, true);
      } else {
        onProjectUpdated(saveData.project, false);
        setNotice(isZh ? "行程与通知配置已保存。" : "Schedule and notification settings saved.");
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  };

  const steps = [
    { id: 1 as const, title: isZh ? "1. 基本信息" : "1. Basic Goal" },
    { id: 2 as const, title: isZh ? "2. AI 信息索取" : "2. AI Intake" },
    { id: 3 as const, title: isZh ? "3. 行程限定与通知" : "3. Schedule & Notify" },
  ];

  const bannerClass =
    "flex items-center gap-2 rounded-md border px-3 py-2 text-xs";

  const isStandby = executionMode === "standby";
  const invokeOrigin =
    typeof window !== "undefined" ? window.location.origin : "";
  const invokeUrl = `${invokeOrigin}/api/projects/${project.id}/invoke`;
  const curlSnippet = [
    `curl -X POST '${invokeUrl || `/api/projects/${project.id}/invoke`}' \\`,
    `  -H 'Content-Type: application/json' \\`,
    `  -H 'Authorization: Bearer ${standbyKey || (project.standby_api_key_prefix ? `${project.standby_api_key_prefix}...` : "<YOUR_STANDBY_KEY>")}' \\`,
    `  -d '{"input":"请检查最近的服务状态并给出建议"}'`,
  ].join("\n");

  return (
    <div className="mx-auto max-w-4xl space-y-4 pb-6">
      {/* 基本信息：Agent 灵魂（名称、核心目标/指令、运行模式），巡查与守候模式均必填可编辑 */}
      <Card>
        <CardContent className="space-y-4 p-5">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <div className="flex flex-wrap items-center gap-2 text-sm font-bold text-foreground">
                {isZh ? "基本信息（Agent 灵魂）" : "Basic Info (Agent Soul)"}
                <Badge
                  variant="outline"
                  className={
                    isStandby
                      ? "gap-1 border-emerald-200 bg-emerald-50 text-[10.5px] font-semibold text-emerald-700"
                      : "gap-1 border-blue-200 bg-blue-50 text-[10.5px] font-semibold text-blue-700"
                  }
                >
                  {isStandby ? (
                    <Webhook className="h-3 w-3" />
                  ) : (
                    <Radio className="h-3 w-3" />
                  )}
                  {isStandby ? (isZh ? "守候" : "Standby") : isZh ? "巡查" : "Patrol"}
                </Badge>
              </div>
              <p className="mt-0.5 text-[11.5px] text-muted-foreground">
                {isZh
                  ? "定义这个 Agent 的身份、职责、判断标准与输出要求——无论是定时巡查还是外部 API 守候调用，都会以这里作为核心指令。"
                  : "Define this Agent's identity, responsibilities, criteria, and output style—used as core instructions for both Patrol and Standby API invocations."}
              </p>
            </div>
            <Button
              type="button"
              size="sm"
              disabled={savingBasic || !name.trim()}
              onClick={() => void handleSaveBasicInfo()}
              className="h-7 px-3 text-xs"
            >
              {savingBasic ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <CheckCircle2 className="h-3.5 w-3.5" />
              )}
              {savingBasic
                ? isZh
                  ? "保存中..."
                  : "Saving..."
                : isZh
                  ? "保存基本信息"
                  : "Save Basic Info"}
            </Button>
          </div>

          <div className="grid grid-cols-1 gap-3">
            <div className="space-y-1.5">
              <Label htmlFor="basic-project-name" className="text-xs font-semibold">
                {isZh ? "项目名称" : "Project Name"}
              </Label>
              <Input
                id="basic-project-name"
                value={name}
                onChange={(e) => {
                  setName(e.target.value);
                  setBasicNotice(null);
                }}
                placeholder={isZh ? "例如：核心交易系统值守 / 法务合同审查助手" : "e.g. Core API Patrol / Contract Review Agent"}
                className="h-8 text-xs"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="basic-project-goal" className="text-xs font-semibold">
                {isZh ? "核心目标与 Agent 灵魂指令" : "Core Goal & Agent Soul Prompt"}
              </Label>
              <Textarea
                id="basic-project-goal"
                rows={4}
                value={goal}
                onChange={(e) => {
                  setGoal(e.target.value);
                  setBasicNotice(null);
                }}
                placeholder={
                  isZh
                    ? "例如：你是一名资深运维/业务审查 Agent。接到任务或巡查数据时，优先查阅已挂载的知识文档与技能插件，按规范输出结构化结论、风险等级与可执行建议。"
                    : "e.g. You are a senior autonomous Agent. Consult mounted knowledge and plugin skills on demand, and return structured conclusions, risk levels, and actionable recommendations."
                }
                className="text-xs leading-relaxed"
              />
            </div>
          </div>

          {basicNotice && (
            <div className="flex items-center gap-1.5 text-[11.5px] text-emerald-700">
              <CheckCircle2 className="h-3.5 w-3.5" />
              {basicNotice}
            </div>
          )}

          <Separator />

          <div className="space-y-2">
            <div>
              <div className="text-xs font-semibold text-foreground">
                {isZh ? "运行模式" : "Execution Mode"}
              </div>
              <p className="mt-0.5 text-[11px] text-muted-foreground">
                {isZh
                  ? "巡查模式按设定行程定时主动值守；守候模式分配专属 API 端点与调用 Key，由外部按需触发。"
                  : "Patrol runs on a schedule; Standby exposes a dedicated API endpoint + key triggered on demand."}
              </p>
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2" role="radiogroup">
              {(
                [
                  {
                    value: "patrol" as const,
                    icon: Radio,
                    title: isZh ? "巡查（Patrol）" : "Patrol",
                    desc: isZh ? "定时主动值守与告警" : "Scheduled checks and alerts",
                    activeClass: "border-blue-500 bg-blue-50 text-blue-700",
                  },
                  {
                    value: "standby" as const,
                    icon: Webhook,
                    title: isZh ? "守候（Standby）" : "Standby",
                    desc: isZh
                      ? "分配专属 API 端点与调用 Key，按需触发"
                      : "Dedicated API endpoint + key, triggered on demand",
                    activeClass: "border-emerald-500 bg-emerald-50 text-emerald-700",
                  },
                ]
              ).map((opt) => {
                const Icon = opt.icon;
                const active = executionMode === opt.value;
                return (
                  <button
                    key={opt.value}
                    type="button"
                    role="radio"
                    aria-checked={active}
                    disabled={savingMode}
                    onClick={() => void handleChangeExecutionMode(opt.value)}
                    className={cn(
                      "flex items-start gap-2 rounded-md border px-3 py-2.5 text-left text-sm transition disabled:opacity-60",
                      active
                        ? opt.activeClass
                        : "border-border bg-white text-slate-600 hover:border-slate-300",
                    )}
                  >
                    <Icon className="mt-0.5 h-4 w-4 shrink-0" />
                    <div className="min-w-0">
                      <div className="text-xs font-semibold">{opt.title}</div>
                      <div className="mt-0.5 text-[11px] leading-snug opacity-80">
                        {opt.desc}
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
          {savingMode && (
            <div className="flex items-center gap-1.5 text-[11.5px] text-muted-foreground">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              {isZh ? "正在切换运行模式..." : "Switching mode..."}
            </div>
          )}
          {modeNotice && (
            <div className="flex items-center gap-1.5 text-[11.5px] text-emerald-700">
              <CheckCircle2 className="h-3.5 w-3.5" />
              {modeNotice}
            </div>
          )}
        </CardContent>
      </Card>

      {/* 守候模式 API 接入 */}
      {isStandby && (
        <Card className="border-emerald-200">
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-1.5 text-sm font-bold">
              <Webhook className="h-4 w-4 text-emerald-600" />
              {isZh ? "守候模式 API 接入" : "Standby Mode API Access"}
            </CardTitle>
            <CardDescription className="text-xs">
              {isZh
                ? "外部系统或 Agent 可通过以下专属端点与调用 Key 按需触发本项目。"
                : "External systems or agents can trigger this project on demand using the endpoint and key below."}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {/* API 端点 */}
            <div className="space-y-1.5">
              <Label className="text-xs font-semibold">
                {isZh ? "API 端点" : "API Endpoint"}
              </Label>
              <div className="flex items-center gap-2 rounded-md border border-border bg-slate-50 px-3 py-2">
                <span className="shrink-0 rounded bg-emerald-100 px-1.5 py-0.5 font-mono text-[10px] font-bold text-emerald-700">
                  POST
                </span>
                <code className="min-w-0 flex-1 truncate font-mono text-[11.5px] text-slate-700">
                  {invokeUrl}
                </code>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="h-7 shrink-0 px-2"
                  onClick={() => void handleCopy("endpoint", invokeUrl)}
                >
                  {copiedField === "endpoint" ? (
                    <Check className="h-3.5 w-3.5 text-emerald-600" />
                  ) : (
                    <Copy className="h-3.5 w-3.5" />
                  )}
                  {copiedField === "endpoint"
                    ? isZh
                      ? "已复制"
                      : "Copied"
                    : isZh
                      ? "复制"
                      : "Copy"}
                </Button>
              </div>
            </div>

            {/* 调用 Key */}
            <div className="space-y-1.5">
              <Label className="flex items-center gap-1.5 text-xs font-semibold">
                <KeyRound className="h-3.5 w-3.5 text-primary" />
                {isZh ? "调用 Key" : "Invocation Key"}
              </Label>
              {standbyKey ? (
                <div className="space-y-1.5 rounded-md border border-amber-200 bg-amber-50 px-3 py-2.5">
                  <div className="flex items-center gap-2">
                    <code className="min-w-0 flex-1 break-all font-mono text-[11.5px] font-semibold text-amber-900">
                      {standbyKey}
                    </code>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="h-7 shrink-0 px-2"
                      onClick={() => void handleCopy("key", standbyKey)}
                    >
                      {copiedField === "key" ? (
                        <Check className="h-3.5 w-3.5 text-emerald-600" />
                      ) : (
                        <Copy className="h-3.5 w-3.5" />
                      )}
                      {copiedField === "key"
                        ? isZh
                          ? "已复制"
                          : "Copied"
                        : isZh
                          ? "复制"
                          : "Copy"}
                    </Button>
                  </div>
                  <p className="text-[11px] leading-snug text-amber-700">
                    {isZh
                      ? "⚠️ 明文 Key 仅此一次显示，请妥善保存；离开页面后将只保留前缀。"
                      : "⚠️ This plaintext key is shown only once — save it now. Only the prefix is kept after you leave."}
                  </p>
                </div>
              ) : (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-border bg-slate-50 px-3 py-2">
                  <code className="font-mono text-[11.5px] text-slate-700">
                    {project.standby_api_key_prefix || (isZh ? "未生成" : "Not generated")}
                  </code>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="h-7 px-2"
                    onClick={() => {
                      if (
                        typeof window !== "undefined" &&
                        !window.confirm(
                          isZh
                            ? "重新生成 Key 后旧 Key 将立即失效，确定继续吗？"
                            : "Generating a new key invalidates the old one. Continue?",
                        )
                      ) {
                        return;
                      }
                      void handleRotateStandbyKey();
                    }}
                    disabled={rotatingKey}
                  >
                    {rotatingKey ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <RotateCw className="h-3.5 w-3.5" />
                    )}
                    {rotatingKey
                      ? isZh
                        ? "生成中..."
                        : "Generating..."
                      : isZh
                        ? "重置 / 重新生成 Key"
                        : "Reset / Regenerate Key"}
                  </Button>
                </div>
              )}
              {standbyKey && (
                <div>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="h-7 px-2"
                    onClick={() => {
                      if (
                        typeof window === "undefined" ||
                        window.confirm(
                          isZh
                            ? "重新生成 Key 后旧 Key 将立即失效，确定继续吗？"
                            : "Generating a new key invalidates the old one. Continue?",
                        )
                      ) {
                        void handleRotateStandbyKey();
                      }
                    }}
                    disabled={rotatingKey}
                  >
                    {rotatingKey ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <RotateCw className="h-3.5 w-3.5" />
                    )}
                    {isZh ? "重置 / 重新生成 Key" : "Reset / Regenerate Key"}
                  </Button>
                </div>
              )}
              {keyNotice && (
                <div className="flex items-center gap-1.5 text-[11.5px] text-emerald-700">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  {keyNotice}
                </div>
              )}
            </div>

            {/* cURL 示例 */}
            <div className="space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <Label className="text-xs font-semibold">
                  {isZh ? "cURL 调用示例" : "cURL Example"}
                </Label>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="h-7 px-2"
                  onClick={() => void handleCopy("curl", curlSnippet)}
                >
                  {copiedField === "curl" ? (
                    <Check className="h-3.5 w-3.5 text-emerald-600" />
                  ) : (
                    <Copy className="h-3.5 w-3.5" />
                  )}
                  {copiedField === "curl"
                    ? isZh
                      ? "已复制"
                      : "Copied"
                    : isZh
                      ? "复制"
                      : "Copy"}
                </Button>
              </div>
              <pre className="overflow-x-auto rounded-md border border-border bg-slate-900 px-3 py-2.5 font-mono text-[11px] leading-relaxed text-slate-100">
                {curlSnippet}
              </pre>
            </div>

            {/* 在线试调 */}
            <div className="space-y-2">
              <Label htmlFor="standby-invoke-input" className="text-xs font-semibold">
                {isZh ? "在线试调（Test Invoke）" : "Test Invoke"}
              </Label>
              <div className="flex flex-wrap items-start gap-2">
                <Textarea
                  id="standby-invoke-input"
                  rows={2}
                  value={invokeInput}
                  onChange={(e) => setInvokeInput(e.target.value)}
                  placeholder={
                    isZh
                      ? "输入要发送给该守候 Agent 的指令，例如：检查订单服务健康状态"
                      : "Enter the instruction to send to this standby agent"
                  }
                  className="min-h-[64px] flex-1 text-xs"
                />
                <Button
                  type="button"
                  size="sm"
                  disabled={invoking || !invokeInput.trim()}
                  onClick={() => void handleTestInvoke()}
                >
                  {invoking ? <Loader2 className="animate-spin" /> : <Send />}
                  {invoking
                    ? isZh
                      ? "执行中..."
                      : "Running..."
                    : isZh
                      ? "发送测试"
                      : "Send Test"}
                </Button>
              </div>
              {invokeError && (
                <div className="rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
                  {invokeError}
                </div>
              )}
              {invokeResult && (
                <div className="space-y-2 rounded-md border border-border bg-slate-50 p-3 text-xs">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge
                      variant={invokeResult.ok ? "success" : "destructive"}
                      className="text-[10.5px]"
                    >
                      {invokeResult.ok
                        ? isZh
                          ? "成功"
                          : "OK"
                        : isZh
                          ? "失败"
                          : "Failed"}
                    </Badge>
                    <Badge variant="outline" className="font-mono text-[10px]">
                      {invokeResult.engine_used}
                    </Badge>
                    <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
                      <Clock className="h-3 w-3" />
                      {invokeResult.duration_ms} ms
                    </span>
                  </div>
                  {invokeResult.summary && (
                    <div>
                      <div className="text-[11px] font-semibold text-slate-700">
                        {isZh ? "摘要" : "Summary"}
                      </div>
                      <p className="mt-0.5 leading-relaxed text-slate-600">
                        {invokeResult.summary}
                      </p>
                    </div>
                  )}
                  {invokeResult.output && (
                    <div>
                      <div className="text-[11px] font-semibold text-slate-700">
                        {isZh ? "输出" : "Output"}
                      </div>
                      <pre className="mt-0.5 max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-md border border-border bg-white px-2.5 py-2 font-mono text-[11px] leading-relaxed text-slate-700">
                        {invokeResult.output}
                      </pre>
                    </div>
                  )}
                </div>
              )}
            </div>
          </CardContent>
        </Card>
      )}

      {/* 顶部步骤条（仅巡查模式） */}
      {!isStandby && (
      <div className="flex flex-wrap items-center gap-1.5 rounded-md border border-border bg-slate-50 p-2">
        {steps.map((s) => {
          const disabled =
            (s.id === 2 && project.intake_questions.length === 0) ||
            (s.id === 3 && !plan);
          const active = activeStep === s.id;
          return (
            <Button
              key={s.id}
              type="button"
              variant={active ? "default" : "ghost"}
              size="sm"
              disabled={disabled}
              onClick={() => setActiveStep(s.id)}
              className={cn(
                "flex-1 text-xs font-semibold",
                !active && !disabled && "text-slate-600",
              )}
            >
              {s.title}
            </Button>
          );
        })}
      </div>
      )}

      {errorMsg && (
        <div className={cn(bannerClass, "border-rose-200 bg-rose-50 text-rose-700")}>
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      {notice && (
        <div className={cn(bannerClass, "border-emerald-200 bg-emerald-50 text-emerald-700")}>
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {/* Step 1: 基本信息 */}
      {!isStandby && activeStep === 1 && (
        <Card>
          <form onSubmit={handleGenerateIntake}>
            <CardHeader>
              <CardTitle className="text-sm font-bold">
                {isZh ? "告诉 AI 这个项目要做什么" : "Describe what this AI Agent should do"}
              </CardTitle>
              <CardDescription className="text-xs">
                {isZh
                  ? "AI 会先分析你的目标，判断需要你补充哪些服务地址、阈值与值守要求。"
                  : "AI will analyze your goal and ask for the required endpoints, thresholds, and schedule preferences."}
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="space-y-1.5">
                <Label htmlFor="wizard-goal" className="text-xs font-semibold">
                  {isZh ? "项目目标与职责描述" : "Project Goal & Responsibilities"}
                </Label>
                <Textarea
                  id="wizard-goal"
                  required
                  rows={4}
                  value={goal}
                  onChange={(e) => setGoal(e.target.value)}
                  placeholder={
                    isZh
                      ? "例如：这是一个全天候运维巡查机器人，负责监控内部核心用户服务与订单服务的接口健康、响应延迟、TLS 证书有效期以及基础安全响应头。"
                      : "e.g. A 24/7 ops patrol agent monitoring internal user & order APIs for availability, latency, TLS cert expiry, and security headers."
                  }
                  className="text-xs leading-relaxed"
                />
              </div>

              <div className="flex justify-end">
                <Button type="submit" size="sm" disabled={loading}>
                  <Sparkles />
                  {loading
                    ? isZh
                      ? "AI 分析所需信息中..."
                      : "AI analyzing..."
                    : isZh
                      ? "让 AI 判断需要哪些信息"
                      : "Ask AI What Info Is Needed"}
                  <ArrowRight />
                </Button>
              </div>
            </CardContent>
          </form>
        </Card>
      )}

      {/* Step 2: AI 信息索取表单 */}
      {!isStandby && activeStep === 2 && (
        <Card>
          <form onSubmit={handleGeneratePlan}>
            <CardHeader>
              <CardTitle className="text-sm font-bold">
                {isZh ? "AI 需要你补充以下信息" : "AI requests the following details"}
              </CardTitle>
              <CardDescription className="text-xs">
                {isZh
                  ? "填写完成后，AI 将自动生成可执行的巡查任务清单、值守行程与输出规范。"
                  : "Once filled in, AI will design an executable schedule, patrol tasks, and output specification."}
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="space-y-3.5">
                {project.intake_questions.map((q) => {
                  const selectOptions =
                    q.options.length > 0 ? q.options : ["basic", "standard"];
                  const selectValue =
                    answers[q.key] ?? q.default ?? selectOptions[0] ?? "standard";
                  return (
                    <div key={q.key} className="space-y-1">
                      <Label htmlFor={`intake-${q.key}`} className="text-xs font-semibold">
                        {q.label}
                        {q.required && <span className="ml-1 text-rose-500">*</span>}
                      </Label>

                      {q.field_type === "textarea" ? (
                        <Textarea
                          id={`intake-${q.key}`}
                          required={q.required}
                          rows={3}
                          value={answers[q.key] ?? ""}
                          onChange={(e) =>
                            setAnswers((prev) => ({ ...prev, [q.key]: e.target.value }))
                          }
                          placeholder={q.placeholder}
                          className="font-mono text-xs"
                        />
                      ) : q.field_type === "select" ? (
                        <Select
                          value={selectValue}
                          onValueChange={(v) =>
                            setAnswers((prev) => ({ ...prev, [q.key]: v }))
                          }
                        >
                          <SelectTrigger id={`intake-${q.key}`} className="h-9 text-xs">
                            <SelectValue placeholder={q.placeholder} />
                          </SelectTrigger>
                          <SelectContent>
                            {selectOptions.map((opt) => (
                              <SelectItem key={opt} value={opt} className="text-xs">
                                {opt}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                      ) : (
                        <Input
                          id={`intake-${q.key}`}
                          type={q.field_type === "number" ? "number" : "text"}
                          required={q.required}
                          value={answers[q.key] ?? ""}
                          onChange={(e) =>
                            setAnswers((prev) => ({ ...prev, [q.key]: e.target.value }))
                          }
                          placeholder={q.placeholder}
                          className="h-9 text-xs"
                        />
                      )}

                      {q.help_text && (
                        <p className="text-[11px] text-muted-foreground">{q.help_text}</p>
                      )}
                    </div>
                  );
                })}
              </div>

              <div className="flex items-center justify-between pt-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setActiveStep(1)}
                >
                  {isZh ? "上一步" : "Back"}
                </Button>
                <Button type="submit" size="sm" disabled={loading}>
                  <Sparkles />
                  {loading
                    ? isZh
                      ? "AI 正在定制巡查行程..."
                      : "AI planning schedule..."
                    : isZh
                      ? "生成 AI 定制行程与输出规范"
                      : "Generate AI Schedule & Output Spec"}
                  <ArrowRight />
                </Button>
              </div>
            </CardContent>
          </form>
        </Card>
      )}

      {/* Step 3: 行程规划、人工限定与通知配置 */}
      {!isStandby && activeStep === 3 && plan && (
        <div className="space-y-4">
          {/* AI 规划摘要 */}
          <Card className="border-primary/30 bg-primary/5">
            <CardContent className="p-4 text-xs text-slate-700">
              <div className="mb-1 flex items-center gap-1.5 font-bold text-primary">
                <Sparkles className="h-3.5 w-3.5" />
                {isZh ? "AI 定制的无人值守方案" : "AI-Designed Autonomous Patrol Plan"}
              </div>
              <p className="leading-relaxed">{plan.summary}</p>
            </CardContent>
          </Card>

          {/* 人工限定行程与输出要求 */}
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-1.5 text-sm font-bold">
                <Clock className="h-4 w-4 text-primary" />
                {isZh
                  ? "人工限定行程与长期输出要求"
                  : "Human-in-the-loop Schedule & Output Guardrails"}
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <div className="space-y-1.5">
                  <Label htmlFor="plan-interval" className="text-xs font-semibold">
                    {isZh ? "巡查频率（分钟）" : "Interval (minutes)"}
                  </Label>
                  <Input
                    id="plan-interval"
                    type="number"
                    min={1}
                    value={plan.interval_minutes}
                    onChange={(e) =>
                      setPlan({
                        ...plan,
                        interval_minutes: Math.max(1, Number(e.target.value) || 15),
                      })
                    }
                    className="h-9 text-xs"
                  />
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="plan-severity" className="text-xs font-semibold">
                    {isZh ? "告警最低触发等级" : "Min Alert Severity"}
                  </Label>
                  <Select
                    value={plan.output_spec.notify_min_severity || "warning"}
                    onValueChange={(v) =>
                      setPlan({
                        ...plan,
                        output_spec: { ...plan.output_spec, notify_min_severity: v },
                      })
                    }
                  >
                    <SelectTrigger id="plan-severity" className="h-9 text-xs">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="info" className="text-xs">
                        info
                      </SelectItem>
                      <SelectItem value="warning" className="text-xs">
                        warning
                      </SelectItem>
                      <SelectItem value="critical" className="text-xs">
                        critical
                      </SelectItem>
                    </SelectContent>
                  </Select>
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="plan-cooldown" className="text-xs font-semibold">
                    {isZh ? "告警冷却窗口（分钟）" : "Alert Cooldown (min)"}
                  </Label>
                  <Input
                    id="plan-cooldown"
                    type="number"
                    min={1}
                    value={notification.cooldown_minutes}
                    onChange={(e) =>
                      setNotification({
                        ...notification,
                        cooldown_minutes: Math.max(1, Number(e.target.value) || 60),
                      })
                    }
                    className="h-9 text-xs"
                  />
                </div>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="plan-instructions" className="text-xs font-semibold">
                  {isZh ? "长期输出规范与约束" : "Long-term Output Specification"}
                </Label>
                <Textarea
                  id="plan-instructions"
                  rows={2}
                  value={plan.output_spec.custom_instructions}
                  onChange={(e) =>
                    setPlan({
                      ...plan,
                      output_spec: {
                        ...plan.output_spec,
                        custom_instructions: e.target.value,
                      },
                    })
                  }
                  className="text-xs"
                />
              </div>

              {/* 任务清单 */}
              <div className="space-y-2">
                <div className="text-xs font-semibold text-slate-700">
                  {isZh ? "已定制的定时值守任务" : "Scheduled Patrol Tasks"}
                </div>
                <div className="space-y-2">
                  {plan.tasks.map((task, idx) => (
                    <label
                      key={`${task.name}-${idx}`}
                      className="flex cursor-pointer items-start gap-2.5 rounded-md border border-border bg-slate-50 p-3 text-xs"
                    >
                      <Checkbox
                        checked={task.enabled}
                        onCheckedChange={(checked) => {
                          const next = [...plan.tasks];
                          next[idx] = { ...task, enabled: checked === true };
                          setPlan({ ...plan, tasks: next });
                        }}
                        className="mt-0.5"
                      />
                      <div>
                        <div className="flex flex-wrap items-center gap-1.5 font-semibold text-slate-700">
                          {task.name}
                          <Badge variant="secondary" className="px-1.5 py-0 text-[10px] uppercase">
                            {task.category}
                          </Badge>
                        </div>
                        <p className="mt-0.5 text-muted-foreground">{task.description}</p>
                      </div>
                    </label>
                  ))}
                </div>
              </div>

              {/* 已解析的巡查服务列表 */}
              <div className="space-y-2">
                <div className="text-xs font-semibold text-slate-700">
                  {isZh
                    ? `纳入值守的服务目标（${plan.patrol_config.services.length} 个）`
                    : `Monitored Service Targets (${plan.patrol_config.services.length})`}
                </div>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {plan.patrol_config.services.map((svc, idx) => (
                    <div
                      key={`${svc.name}-${idx}`}
                      className="rounded-md border border-border bg-white px-3 py-2 text-xs"
                    >
                      <div className="font-semibold text-foreground">{svc.name}</div>
                      <div className="truncate font-mono text-[11px] text-muted-foreground">
                        {svc.base_url}
                        {svc.health.path}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </CardContent>
          </Card>

          {/* 执行节点选择（本地控制面 vs 远程 Target Runner） */}
          <Card className="bg-slate-50">
            <CardContent className="space-y-1.5 p-4">
              <Label htmlFor="plan-runner" className="flex items-center gap-1.5 text-xs font-semibold">
                <Cpu className="h-3.5 w-3.5 text-primary" />
                {isZh ? "执行节点（Target Runner）" : "Execution Target Runner"}
              </Label>
              <Select
                value={runnerId === null ? "local" : String(runnerId)}
                onValueChange={(v) => setRunnerId(v === "local" ? null : Number(v))}
              >
                <SelectTrigger id="plan-runner" className="h-9 bg-white text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="local" className="text-xs">
                    {isZh
                      ? "本地控制面直连（适用于公网或同网络目标）"
                      : "Local Control Plane (direct probe)"}
                  </SelectItem>
                  {runners.map((r) => (
                    <SelectItem key={r.id} value={String(r.id)} className="text-xs">
                      {r.name} ({r.status}){r.hostname ? ` · ${r.hostname}` : ""}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <p className="text-[11px] text-muted-foreground">
                {isZh
                  ? "目标服务在隔离内网/VPC 时，请在左侧「节点 (Runners)」注册并在目标内网运行 Runner，再在此绑定。"
                  : "For private VPC/cluster targets, register a Runner in the left Runners panel and bind it here."}
              </p>
            </CardContent>
          </Card>

          {/* 链接通知通道 */}
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-1.5 text-sm font-bold">
                <Bell className="h-4 w-4 text-primary" />
                {isZh ? "链接通知通道（可选）" : "Connect Notifications (Optional)"}
              </CardTitle>
            </CardHeader>
            <CardContent className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="notify-feishu-url" className="text-xs font-medium">
                  {isZh ? "飞书机器人 Webhook URL" : "Feishu Bot Webhook URL"}
                </Label>
                <Input
                  id="notify-feishu-url"
                  type="url"
                  value={notification.feishu_webhook_url}
                  onChange={(e) =>
                    setNotification({ ...notification, feishu_webhook_url: e.target.value })
                  }
                  placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..."
                  className="h-9 text-xs"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="notify-feishu-secret" className="text-xs font-medium">
                  {isZh ? "飞书签名密钥 Secret" : "Feishu Signing Secret"}
                </Label>
                <Input
                  id="notify-feishu-secret"
                  type="password"
                  value={notification.feishu_webhook_secret}
                  onChange={(e) =>
                    setNotification({ ...notification, feishu_webhook_secret: e.target.value })
                  }
                  placeholder={isZh ? "未启用加签可留空" : "Optional"}
                  className="h-9 text-xs"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="notify-generic-url" className="text-xs font-medium">
                  {isZh ? "通用 Webhook URL" : "Generic Webhook URL"}
                </Label>
                <Input
                  id="notify-generic-url"
                  type="url"
                  value={notification.generic_webhook_url}
                  onChange={(e) =>
                    setNotification({ ...notification, generic_webhook_url: e.target.value })
                  }
                  placeholder="https://alerts.internal/webhook"
                  className="h-9 text-xs"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="notify-generic-token" className="text-xs font-medium">
                  {isZh ? "通用 Webhook Bearer Token" : "Generic Webhook Token"}
                </Label>
                <Input
                  id="notify-generic-token"
                  type="password"
                  value={notification.generic_webhook_token}
                  onChange={(e) =>
                    setNotification({ ...notification, generic_webhook_token: e.target.value })
                  }
                  placeholder={isZh ? "可选" : "Optional"}
                  className="h-9 text-xs"
                />
              </div>
            </CardContent>
          </Card>

          {/* 底部提交操作 */}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setActiveStep(2)}
            >
              {isZh ? "返回修改信息" : "Back to Intake"}
            </Button>
            <div className="flex flex-wrap items-center gap-2">
              {onRunNow && project.status === "active" && (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={onRunNow}
                >
                  <Play />
                  {isZh ? "立即巡查" : "Run Now"}
                </Button>
              )}
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={loading}
                onClick={() => void handleSavePlan(false)}
              >
                <Save />
                {isZh ? "仅保存配置" : "Save Only"}
              </Button>
              <Button
                type="button"
                size="sm"
                disabled={loading}
                onClick={() => void handleSavePlan(true)}
              >
                <Play />
                {loading
                  ? isZh
                    ? "启动并执行首轮巡查中..."
                    : "Activating & running first patrol..."
                  : isZh
                    ? "确认并启动无人值守"
                    : "Confirm & Start Autonomous Patrol"}
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* 挂载知识上下文 + 执行引擎（任意步骤都可见） */}
      <Card>
        <CardContent className="space-y-4 p-5">
          <div>
            <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
              <div>
                <div className="flex items-center gap-1.5 text-sm font-bold text-foreground">
                  <BookOpen className="h-4 w-4 text-primary" />
                  {isZh ? "挂载知识上下文" : "Mounted Knowledge Context"}
                </div>
                <p className="mt-0.5 text-[11.5px] text-muted-foreground">
                  {isZh
                    ? "挂载「知识」中的文件夹或 Markdown 笔记，AI 在信息索取与行程规划时会自动读取这些内容。"
                    : "Mount folders or Markdown notes from Knowledge; AI will use them during intake and planning."}
                </p>
              </div>
              <Button
                type="button"
                size="sm"
                disabled={savingMounts || !mountsDirty}
                onClick={() => void handleSaveMounts()}
              >
                <Save />
                {savingMounts
                  ? isZh
                    ? "保存中..."
                    : "Saving..."
                  : isZh
                    ? "保存挂载"
                    : "Save mounts"}
              </Button>
            </div>
            <KnowledgeMountPicker
              value={knowledgeMounts}
              onChange={setKnowledgeMounts}
              title={isZh ? "选择要挂载的文件夹 / 笔记" : "Choose folders / notes to mount"}
            />
            {mountNotice && (
              <div className="mt-2 flex items-center gap-1.5 text-[11.5px] text-emerald-700">
                <CheckCircle2 className="h-3.5 w-3.5" />
                {mountNotice}
              </div>
            )}
          </div>

          <Separator />

          {/* 挂载插件技能（Agent Skills） */}
          <div>
            <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
              <div>
                <div className="flex items-center gap-1.5 text-sm font-bold text-foreground">
                  <Puzzle className="h-4 w-4 text-[#2563eb]" />
                  {isZh ? "挂载插件技能" : "Mounted Plugin Skills"}
                </div>
                <p className="mt-0.5 text-[11.5px] text-muted-foreground">
                  {isZh
                    ? "将自定义插件作为 Agent Skill 挂载到本项目，AI 在执行值守任务时可调用这些插件能力。"
                    : "Mount custom plugins as Agent Skills so the AI can invoke them while running this project."}
                </p>
              </div>
              <Button
                type="button"
                size="sm"
                disabled={savingPluginMounts || !pluginMountsDirty}
                onClick={() => void handleSavePluginMounts()}
              >
                <Save />
                {savingPluginMounts
                  ? isZh
                    ? "保存中..."
                    : "Saving..."
                  : isZh
                    ? "保存插件挂载"
                    : "Save Skills"}
              </Button>
            </div>
            <PluginMountPicker
              value={pluginMounts}
              onChange={setPluginMounts}
              title={isZh ? "选择要挂载的技能插件" : "Choose skill plugins to mount"}
            />
            {pluginMountNotice && (
              <div className="mt-2 flex items-center gap-1.5 text-[11.5px] text-emerald-700">
                <CheckCircle2 className="h-3.5 w-3.5" />
                {pluginMountNotice}
              </div>
            )}
          </div>

          <Separator />

          {/* 执行引擎（内置 / Codex CLI / Claude Code CLI） */}
          <div>
            <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
              <div>
                <div className="text-sm font-bold text-foreground">
                  {isZh ? "执行引擎" : "Execution Engine"}
                </div>
                <p className="mt-0.5 text-[11.5px] text-muted-foreground">
                  {isZh
                    ? "选择该项目的 AI 执行引擎：内置分析器，或本机已安装的 Codex / Claude Code CLI。"
                    : "Choose the AI runtime for this project: built-in analyzer, or a local Codex / Claude Code CLI."}
                </p>
              </div>
              <Button
                type="button"
                size="sm"
                disabled={savingEngine || !engineDirty}
                onClick={() => void handleSaveEngine()}
              >
                <Save />
                {savingEngine
                  ? isZh
                    ? "保存中..."
                    : "Saving..."
                  : isZh
                    ? "保存引擎"
                    : "Save engine"}
              </Button>
            </div>
            <EngineSelector
              engines={engines}
              value={runtimeEngine}
              onChange={setRuntimeEngine}
              isZh={isZh}
              hideTitle
            />
            {engineNotice && (
              <div className="mt-2 flex items-center gap-1.5 text-[11.5px] text-emerald-700">
                <CheckCircle2 className="h-3.5 w-3.5" />
                {engineNotice}
              </div>
            )}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
