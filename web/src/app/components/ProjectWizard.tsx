"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Bell,
  BookOpen,
  CheckCircle2,
  Clock,
  Cpu,
  Play,
  Puzzle,
  Save,
  Sparkles,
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
  NotificationConfig,
  ProjectPlan,
  ProjectRecord,
  RunnerRecord,
  RuntimeEngine,
} from "@/types/patrol";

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

  const [goal, setGoal] = useState(project.goal || "");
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
    setGoal(project.goal || "");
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
    setMountNotice(null);
    setPluginMountNotice(null);
    setEngineNotice(null);
    setActiveStep(project.plan ? 3 : project.intake_questions.length > 0 ? 2 : 1);
    setErrorMsg(null);
    setNotice(null);
    // 仅在切换项目或后端项目真正更新(updated_at变化)时同步，避免轮询清空用户输入
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [syncKey]);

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

  return (
    <div className="mx-auto max-w-4xl space-y-4 pb-6">
      {/* 顶部步骤条 */}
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
      {activeStep === 1 && (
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
      {activeStep === 2 && (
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
      {activeStep === 3 && plan && (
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
