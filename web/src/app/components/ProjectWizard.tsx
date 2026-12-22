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
  Save,
  Sparkles,
} from "lucide-react";
import { useI18n } from "@/i18n/I18nProvider";
import { EngineSelector } from "./EngineSelector";
import { KnowledgeMountPicker } from "./KnowledgeMountPicker";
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
  onUpdated: (project: ProjectRecord, activated?: boolean) => void;
}

export function ProjectWizard({ project, runners, onUpdated }: ProjectWizardProps) {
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
  // 仅保存知识挂载时更新了 updated_at，跳过同步以免重置用户正在编辑的表单内容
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
    setRuntimeEngine(project.runtime_engine ?? "builtin");
    setMountNotice(null);
    setEngineNotice(null);
    setActiveStep(project.plan ? 3 : project.intake_questions.length > 0 ? 2 : 1);
    setErrorMsg(null);
    setNotice(null);
    // 仅在切换项目或后端项目真正更新(updated_at变化)时同步，避免15秒轮询清空用户输入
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
      onUpdated(updated, false);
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
      onUpdated(updated, false);
      setMountNotice(isZh ? "知识挂载已保存。" : "Knowledge mounts saved.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingMounts(false);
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
      onUpdated(data.project);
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
      onUpdated(data.project);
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
        onUpdated(actData.project, true);
      } else {
        onUpdated(saveData.project, false);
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

  return (
    <div className="mx-auto max-w-4xl px-5 py-5">
      {/* 顶部步骤条 */}
      <div className="mb-5 flex flex-wrap items-center gap-2 rounded-md border border-[#e2dfec] bg-[#faf9fc] p-2">
        {steps.map((s) => {
          const disabled =
            (s.id === 2 && project.intake_questions.length === 0) ||
            (s.id === 3 && !plan);
          const active = activeStep === s.id;
          return (
            <button
              key={s.id}
              type="button"
              disabled={disabled}
              onClick={() => setActiveStep(s.id)}
              className={`flex-1 rounded px-3 py-2 text-xs font-semibold transition ${
                active
                  ? "bg-[#2563eb] text-white shadow-xs"
                  : disabled
                    ? "cursor-not-allowed text-[#b2abc2]"
                    : "text-[#4b4259] hover:bg-white"
              }`}
            >
              {s.title}
            </button>
          );
        })}
      </div>

      {errorMsg && (
        <div className="mb-4 flex items-center gap-2 rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      {notice && (
        <div className="mb-4 flex items-center gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-700">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {/* Step 1: 基本信息 */}
      {activeStep === 1 && (
        <form onSubmit={handleGenerateIntake} className="space-y-4 rounded-md border border-[#e2dfec] bg-white p-5">
          <div>
            <h2 className="text-sm font-bold text-[#1d1729]">
              {isZh ? "告诉 AI 这个项目要做什么" : "Describe what this AI Agent should do"}
            </h2>
            <p className="mt-1 text-xs text-[#6e6580]">
              {isZh
                ? "AI 会先分析你的目标，判断需要你补充哪些服务地址、阈值与值守要求。"
                : "AI will analyze your goal and ask for the required endpoints, thresholds, and schedule preferences."}
            </p>
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-semibold text-[#3e3446]">
              {isZh ? "项目目标与职责描述" : "Project Goal & Responsibilities"}
            </label>
            <textarea
              required
              rows={4}
              value={goal}
              onChange={(e) => setGoal(e.target.value)}
              placeholder={
                isZh
                  ? "例如：这是一个全天候运维巡查机器人，负责监控内部核心用户服务与订单服务的接口健康、响应延迟、TLS 证书有效期以及基础安全响应头。"
                  : "e.g. A 24/7 ops patrol agent monitoring internal user & order APIs for availability, latency, TLS cert expiry, and security headers."
              }
              className="w-full rounded-md border border-[#d9d5e3] bg-white px-3 py-2 text-xs leading-relaxed text-[#1d1729] outline-none focus:border-[#2563eb]"
            />
          </div>

          <div className="flex justify-end">
            <button
              type="submit"
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-md bg-[#2563eb] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1d4ed8] disabled:opacity-60"
            >
              <Sparkles className="h-3.5 w-3.5" />
              {loading
                ? isZh
                  ? "AI 分析所需信息中..."
                  : "AI analyzing..."
                : isZh
                  ? "让 AI 判断需要哪些信息"
                  : "Ask AI What Info Is Needed"}
              <ArrowRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </form>
      )}

      {/* Step 2: AI 信息索取表单 */}
      {activeStep === 2 && (
        <form onSubmit={handleGeneratePlan} className="space-y-4 rounded-md border border-[#e2dfec] bg-white p-5">
          <div>
            <h2 className="text-sm font-bold text-[#1d1729]">
              {isZh ? "AI 需要你补充以下信息" : "AI requests the following details"}
            </h2>
            <p className="mt-1 text-xs text-[#6e6580]">
              {isZh
                ? "填写完成后，AI 将自动生成可执行的巡查任务清单、值守行程与输出规范。"
                : "Once filled in, AI will design an executable schedule, patrol tasks, and output specification."}
            </p>
          </div>

          <div className="space-y-3.5">
            {project.intake_questions.map((q) => (
              <div key={q.key}>
                <label className="mb-1 block text-xs font-semibold text-[#2b223d]">
                  {q.label}
                  {q.required && <span className="ml-1 text-rose-500">*</span>}
                </label>

                {q.field_type === "textarea" ? (
                  <textarea
                    required={q.required}
                    rows={3}
                    value={answers[q.key] ?? ""}
                    onChange={(e) => setAnswers((prev) => ({ ...prev, [q.key]: e.target.value }))}
                    placeholder={q.placeholder}
                    className="w-full rounded-md border border-[#d9d5e3] bg-white px-3 py-2 font-mono text-xs text-[#1d1729] outline-none focus:border-[#2563eb]"
                  />
                ) : q.field_type === "select" ? (
                  <select
                    value={answers[q.key] ?? q.default}
                    onChange={(e) => setAnswers((prev) => ({ ...prev, [q.key]: e.target.value }))}
                    className="w-full rounded-md border border-[#d9d5e3] bg-white px-3 py-2 text-xs text-[#1d1729] outline-none focus:border-[#2563eb]"
                  >
                    {(q.options.length ? q.options : ["basic", "standard"]).map((opt) => (
                      <option key={opt} value={opt}>
                        {opt}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    type={q.field_type === "number" ? "number" : "text"}
                    required={q.required}
                    value={answers[q.key] ?? ""}
                    onChange={(e) => setAnswers((prev) => ({ ...prev, [q.key]: e.target.value }))}
                    placeholder={q.placeholder}
                    className="w-full rounded-md border border-[#d9d5e3] bg-white px-3 py-2 text-xs text-[#1d1729] outline-none focus:border-[#2563eb]"
                  />
                )}

                {q.help_text && <p className="mt-1 text-[11px] text-[#8b829c]">{q.help_text}</p>}
              </div>
            ))}
          </div>

          <div className="flex items-center justify-between pt-2">
            <button
              type="button"
              onClick={() => setActiveStep(1)}
              className="rounded-md border border-[#d9d5e3] bg-white px-3 py-2 text-xs font-medium text-[#3e3446] hover:bg-[#faf9fc]"
            >
              {isZh ? "上一步" : "Back"}
            </button>
            <button
              type="submit"
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-md bg-[#2563eb] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1d4ed8] disabled:opacity-60"
            >
              <Sparkles className="h-3.5 w-3.5" />
              {loading
                ? isZh
                  ? "AI 正在定制巡查行程..."
                  : "AI planning schedule..."
                : isZh
                  ? "生成 AI 定制行程与输出规范"
                  : "Generate AI Schedule & Output Spec"}
              <ArrowRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </form>
      )}

      {/* Step 3: 行程规划、人工限定与通知配置 */}
      {activeStep === 3 && plan && (
        <div className="space-y-4">
          {/* AI 规划摘要 */}
          <div className="rounded-md border border-[#bfdbfe] bg-[#eff6ff] p-4 text-xs text-[#2b223d]">
            <div className="mb-1 flex items-center gap-1.5 font-bold text-[#1e40af]">
              <Sparkles className="h-3.5 w-3.5" />
              {isZh ? "AI 定制的无人值守方案" : "AI-Designed Autonomous Patrol Plan"}
            </div>
            <p className="leading-relaxed">{plan.summary}</p>
          </div>

          {/* 人工限定行程与输出要求 */}
          <div className="space-y-4 rounded-md border border-[#e2dfec] bg-white p-5">
            <div className="flex items-center gap-1.5 text-sm font-bold text-[#1d1729]">
              <Clock className="h-4 w-4 text-[#2563eb]" />
              {isZh ? "人工限定行程与长期输出要求" : "Human-in-the-loop Schedule & Output Guardrails"}
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-xs font-semibold text-[#3e3446]">
                  {isZh ? "巡查频率（分钟）" : "Interval (minutes)"}
                </label>
                <input
                  type="number"
                  min={1}
                  value={plan.interval_minutes}
                  onChange={(e) =>
                    setPlan({ ...plan, interval_minutes: Math.max(1, Number(e.target.value) || 15) })
                  }
                  className="w-full rounded-md border border-[#d9d5e3] px-3 py-1.5 text-xs text-[#1d1729] outline-none focus:border-[#2563eb]"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold text-[#3e3446]">
                  {isZh ? "告警最低触发等级" : "Min Alert Severity"}
                </label>
                <select
                  value={plan.output_spec.notify_min_severity}
                  onChange={(e) =>
                    setPlan({
                      ...plan,
                      output_spec: { ...plan.output_spec, notify_min_severity: e.target.value },
                    })
                  }
                  className="w-full rounded-md border border-[#d9d5e3] bg-white px-3 py-1.5 text-xs text-[#1d1729] outline-none focus:border-[#2563eb]"
                >
                  <option value="info">info</option>
                  <option value="warning">warning</option>
                  <option value="critical">critical</option>
                </select>
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold text-[#3e3446]">
                  {isZh ? "告警冷却窗口（分钟）" : "Alert Cooldown (min)"}
                </label>
                <input
                  type="number"
                  min={1}
                  value={notification.cooldown_minutes}
                  onChange={(e) =>
                    setNotification({
                      ...notification,
                      cooldown_minutes: Math.max(1, Number(e.target.value) || 60),
                    })
                  }
                  className="w-full rounded-md border border-[#d9d5e3] px-3 py-1.5 text-xs text-[#1d1729] outline-none focus:border-[#2563eb]"
                />
              </div>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-[#3e3446]">
                {isZh ? "长期输出规范与约束" : "Long-term Output Specification"}
              </label>
              <textarea
                rows={2}
                value={plan.output_spec.custom_instructions}
                onChange={(e) =>
                  setPlan({
                    ...plan,
                    output_spec: { ...plan.output_spec, custom_instructions: e.target.value },
                  })
                }
                className="w-full rounded-md border border-[#d9d5e3] px-3 py-2 text-xs text-[#1d1729] outline-none focus:border-[#2563eb]"
              />
            </div>

            {/* 任务清单 */}
            <div>
              <div className="mb-2 text-xs font-semibold text-[#3e3446]">
                {isZh ? "已定制的定时值守任务" : "Scheduled Patrol Tasks"}
              </div>
              <div className="space-y-2">
                {plan.tasks.map((task, idx) => (
                  <label
                    key={`${task.name}-${idx}`}
                    className="flex cursor-pointer items-start gap-2.5 rounded-md border border-[#e6e4ec] bg-[#faf9fc] p-3 text-xs"
                  >
                    <input
                      type="checkbox"
                      checked={task.enabled}
                      onChange={(e) => {
                        const next = [...plan.tasks];
                        next[idx] = { ...task, enabled: e.target.checked };
                        setPlan({ ...plan, tasks: next });
                      }}
                      className="mt-0.5 h-3.5 w-3.5 rounded border-[#cfcadd] text-[#2563eb]"
                    />
                    <div>
                      <div className="font-semibold text-[#2b223d]">
                        {task.name}{" "}
                        <span className="ml-1 rounded bg-[#eff6ff] px-1.5 py-0.5 text-[10px] uppercase text-[#1d4ed8]">
                          {task.category}
                        </span>
                      </div>
                      <p className="mt-0.5 text-[#6e6580]">{task.description}</p>
                    </div>
                  </label>
                ))}
              </div>
            </div>

            {/* 已解析的巡查服务列表 */}
            <div>
              <div className="mb-2 text-xs font-semibold text-[#3e3446]">
                {isZh
                  ? `纳入值守的服务目标（${plan.patrol_config.services.length} 个）`
                  : `Monitored Service Targets (${plan.patrol_config.services.length})`}
              </div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {plan.patrol_config.services.map((svc, idx) => (
                  <div
                    key={`${svc.name}-${idx}`}
                    className="rounded-md border border-[#e6e4ec] bg-white px-3 py-2 text-xs"
                  >
                    <div className="font-semibold text-[#1d1729]">{svc.name}</div>
                    <div className="truncate font-mono text-[11px] text-[#6e6580]">
                      {svc.base_url}
                      {svc.health.path}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>

            {/* 执行节点选择（本地控制面 vs 远程 Target Runner） */}
            <div className="rounded-md border border-[#e6e4ec] bg-[#faf9fc] p-3.5">
              <div className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold text-[#1d1729]">
                <Cpu className="h-3.5 w-3.5 text-[#2563eb]" />
                {isZh ? "执行节点（Target Runner）" : "Execution Target Runner"}
              </div>
              <select
                value={runnerId === null ? "local" : String(runnerId)}
                onChange={(e) =>
                  setRunnerId(e.target.value === "local" ? null : Number(e.target.value))
                }
                className="w-full rounded-md border border-[#d9d5e3] bg-white px-3 py-1.5 text-xs text-[#1d1729] outline-none focus:border-[#2563eb]"
              >
                <option value="local">
                  {isZh
                    ? "本地控制面直连（适用于公网或同网络目标）"
                    : "Local Control Plane (direct probe)"}
                </option>
                {runners.map((r) => (
                  <option key={r.id} value={String(r.id)}>
                    {r.name} ({r.status}){r.hostname ? ` · ${r.hostname}` : ""}
                  </option>
                ))}
              </select>
              <p className="mt-1 text-[11px] text-[#6e6580]">
                {isZh
                  ? "目标服务在隔离内网/VPC 时，请在左侧「节点 (Runners)」注册并在目标内网运行 Runner，再在此绑定。"
                  : "For private VPC/cluster targets, register a Runner in the left Runners panel and bind it here."}
              </p>
            </div>

            {/* 链接通知通道 */}
          <div className="space-y-3 rounded-md border border-[#e2dfec] bg-white p-5">
            <div className="flex items-center gap-1.5 text-sm font-bold text-[#1d1729]">
              <Bell className="h-4 w-4 text-[#2563eb]" />
              {isZh ? "链接通知通道（可选）" : "Connect Notifications (Optional)"}
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-medium text-[#3e3446]">
                  {isZh ? "飞书机器人 Webhook URL" : "Feishu Bot Webhook URL"}
                </label>
                <input
                  type="url"
                  value={notification.feishu_webhook_url}
                  onChange={(e) =>
                    setNotification({ ...notification, feishu_webhook_url: e.target.value })
                  }
                  placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..."
                  className="w-full rounded-md border border-[#d9d5e3] px-3 py-1.5 text-xs outline-none focus:border-[#2563eb]"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-[#3e3446]">
                  {isZh ? "飞书签名密钥 Secret" : "Feishu Signing Secret"}
                </label>
                <input
                  type="password"
                  value={notification.feishu_webhook_secret}
                  onChange={(e) =>
                    setNotification({ ...notification, feishu_webhook_secret: e.target.value })
                  }
                  placeholder={isZh ? "未启用加签可留空" : "Optional"}
                  className="w-full rounded-md border border-[#d9d5e3] px-3 py-1.5 text-xs outline-none focus:border-[#2563eb]"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-[#3e3446]">
                  {isZh ? "通用 Webhook URL" : "Generic Webhook URL"}
                </label>
                <input
                  type="url"
                  value={notification.generic_webhook_url}
                  onChange={(e) =>
                    setNotification({ ...notification, generic_webhook_url: e.target.value })
                  }
                  placeholder="https://alerts.internal/webhook"
                  className="w-full rounded-md border border-[#d9d5e3] px-3 py-1.5 text-xs outline-none focus:border-[#2563eb]"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-[#3e3446]">
                  {isZh ? "通用 Webhook Bearer Token" : "Generic Webhook Token"}
                </label>
                <input
                  type="password"
                  value={notification.generic_webhook_token}
                  onChange={(e) =>
                    setNotification({ ...notification, generic_webhook_token: e.target.value })
                  }
                  placeholder={isZh ? "可选" : "Optional"}
                  className="w-full rounded-md border border-[#d9d5e3] px-3 py-1.5 text-xs outline-none focus:border-[#2563eb]"
                />
              </div>
            </div>
          </div>

          {/* 底部提交操作 */}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <button
              type="button"
              onClick={() => setActiveStep(2)}
              className="rounded-md border border-[#d9d5e3] bg-white px-3 py-2 text-xs font-medium text-[#3e3446] hover:bg-[#faf9fc]"
            >
              {isZh ? "返回修改信息" : "Back to Intake"}
            </button>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={loading}
                onClick={() => void handleSavePlan(false)}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#d9d5e3] bg-white px-3.5 py-2 text-xs font-medium text-[#2b223d] hover:bg-[#faf9fc] disabled:opacity-60"
              >
                <Save className="h-3.5 w-3.5" />
                {isZh ? "仅保存配置" : "Save Only"}
              </button>
              <button
                type="button"
                disabled={loading}
                onClick={() => void handleSavePlan(true)}
                className="inline-flex items-center gap-1.5 rounded-md bg-[#2563eb] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1d4ed8] disabled:opacity-60"
              >
                <Play className="h-3.5 w-3.5" />
                {loading
                  ? isZh
                    ? "启动并执行首轮巡查中..."
                    : "Activating & running first patrol..."
                  : isZh
                    ? "确认并启动无人值守"
                    : "Confirm & Start Autonomous Patrol"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 挂载知识上下文（任意步骤都可见） */}
      <div className="mt-4 rounded-md border border-slate-200 bg-white p-5">
        <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
          <div>
            <div className="flex items-center gap-1.5 text-sm font-bold text-slate-900">
              <BookOpen className="h-4 w-4 text-blue-600" />
              {isZh ? "挂载知识上下文" : "Mounted Knowledge Context"}
            </div>
            <p className="mt-0.5 text-[11.5px] text-slate-500">
              {isZh
                ? "挂载「知识」中的文件夹或 Markdown 笔记，AI 在信息索取与行程规划时会自动读取这些内容。"
                : "Mount folders or Markdown notes from Knowledge; AI will use them during intake and planning."}
            </p>
          </div>
          <button
            type="button"
            disabled={savingMounts || !mountsDirty}
            onClick={() => void handleSaveMounts()}
            className="inline-flex items-center gap-1.5 rounded-md bg-[#2563eb] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#1d4ed8] disabled:opacity-50"
          >
            <Save className="h-3.5 w-3.5" />
            {savingMounts ? (isZh ? "保存中..." : "Saving...") : isZh ? "保存挂载" : "Save mounts"}
          </button>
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

        {/* 执行引擎（内置 / Codex CLI / Claude Code CLI） */}
        <div className="mt-4 border-t border-slate-100 pt-4">
          <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
            <div>
              <div className="text-sm font-bold text-slate-900">
                {isZh ? "执行引擎" : "Execution Engine"}
              </div>
              <p className="mt-0.5 text-[11.5px] text-slate-500">
                {isZh
                  ? "选择该项目的 AI 执行引擎：内置分析器，或本机已安装的 Codex / Claude Code CLI。"
                  : "Choose the AI runtime for this project: built-in analyzer, or a local Codex / Claude Code CLI."}
              </p>
            </div>
            <button
              type="button"
              disabled={savingEngine || !engineDirty}
              onClick={() => void handleSaveEngine()}
              className="inline-flex items-center gap-1.5 rounded-md bg-[#2563eb] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#1d4ed8] disabled:opacity-50"
            >
              <Save className="h-3.5 w-3.5" />
              {savingEngine
                ? isZh
                  ? "保存中..."
                  : "Saving..."
                : isZh
                  ? "保存引擎"
                  : "Save engine"}
            </button>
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
      </div>
    </div>
  );
}
