"use client";

import { FormEvent, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import {
  ArrowRight,
  BookOpen,
  Bot,
  Clock,
  Plus,
  Puzzle,
  Radio,
  RefreshCw,
  Trash2,
  Webhook,
  X,
} from "lucide-react";
import { useI18n } from "@/i18n/I18nProvider";
import type {
  EngineInfo,
  ExecutionMode,
  ProjectRecord,
  ProjectStatus,
  RuntimeEngine,
  SandboxQueueStatus,
} from "@/types/patrol";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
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
import { Textarea } from "@/components/ui/textarea";
import { EngineSelector, engineLabel } from "@/app/components/EngineSelector";
import { KnowledgeMountPicker } from "@/app/components/KnowledgeMountPicker";
import { PluginMountPicker } from "@/app/components/PluginMountPicker";

type BadgeVariant = React.ComponentProps<typeof Badge>["variant"];

interface ProjectsClientProps {
  initialProjects: ProjectRecord[];
  initialEngines: EngineInfo[];
  initialQueue: SandboxQueueStatus;
}

const STATUS_VARIANT: Record<ProjectStatus, BadgeVariant> = {
  draft: "secondary",
  intake: "secondary",
  planning: "default",
  active: "success",
  paused: "warning",
};

function statusLabel(status: ProjectStatus, isZh: boolean): string {
  const labels: Record<ProjectStatus, { zh: string; en: string }> = {
    draft: { zh: "待输入目标", en: "Draft" },
    intake: { zh: "信息索取中", en: "AI Intake" },
    planning: { zh: "行程待确认", en: "Plan Review" },
    active: { zh: "无人值守运行中", en: "Autonomous" },
    paused: { zh: "已暂停", en: "Paused" },
  };
  return isZh ? labels[status].zh : labels[status].en;
}

function relativeTime(iso: string | null | undefined, isZh: boolean): string {
  if (!iso) return "-";
  const ts = new Date(iso).getTime();
  if (Number.isNaN(ts)) return "-";
  const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  if (diffSec < 60) return isZh ? `${diffSec}秒前` : `${diffSec}s ago`;
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return isZh ? `${diffMin}分钟前` : `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return isZh ? `${diffHr}小时前` : `${diffHr}hr ago`;
  const diffDay = Math.floor(diffHr / 24);
  return isZh ? `${diffDay}天前` : `${diffDay}d ago`;
}

export function ProjectsClient({
  initialProjects,
  initialEngines,
  initialQueue,
}: ProjectsClientProps) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { locale } = useI18n();
  const isZh = locale === "zh";

  const [projects, setProjects] = useState<ProjectRecord[]>(initialProjects);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Create form
  const [name, setName] = useState("");
  const [goal, setGoal] = useState("");
  const [runtimeEngine, setRuntimeEngine] = useState<RuntimeEngine>("builtin");
  const [executionMode, setExecutionMode] = useState<ExecutionMode>("patrol");
  const [knowledgeMounts, setKnowledgeMounts] = useState<string[]>([]);
  const [pluginMounts, setPluginMounts] = useState<number[]>([]);
  const [creating, setCreating] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  useEffect(() => {
    setProjects(initialProjects);
  }, [initialProjects]);

  useEffect(() => {
    if (searchParams.get("new") === "1") {
      setDialogOpen(true);
    }
  }, [searchParams]);

  const handleOpenChange = (open: boolean) => {
    setDialogOpen(open);
    if (!open) {
      setFormError(null);
      if (searchParams.get("new") === "1") {
        const params = new URLSearchParams(searchParams.toString());
        params.delete("new");
        const qs = params.toString();
        router.replace(qs ? `/projects?${qs}` : "/projects", { scroll: false });
      }
    }
  };

  const handleRefresh = () => {
    setRefreshing(true);
    router.refresh();
    // router.refresh() has no completion promise; release the spinner shortly after.
    window.setTimeout(() => setRefreshing(false), 600);
  };

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim()) {
      setFormError(isZh ? "请填写项目名称" : "Project name is required");
      return;
    }
    setCreating(true);
    setFormError(null);
    setErrorMsg(null);
    try {
      const res = await fetch("/api/projects", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: name.trim(),
          role: "ops_patrol",
          goal: goal.trim(),
          knowledge_mounts: knowledgeMounts,
          plugin_mounts: pluginMounts,
          runtime_engine: runtimeEngine,
          execution_mode: executionMode,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      const created: ProjectRecord = data.project;
      if (data.standby_api_key && typeof window !== "undefined") {
        try {
          window.sessionStorage.setItem(
            `inno_scout_standby_key_${created.id}`,
            String(data.standby_api_key),
          );
        } catch {
          // sessionStorage 不可用时忽略，用户可在项目配置页重置 Key
        }
      }
      setDialogOpen(false);
      setName("");
      setGoal("");
      setRuntimeEngine("builtin");
      setExecutionMode("patrol");
      setKnowledgeMounts([]);
      setPluginMounts([]);
      setFormError(null);
      router.refresh();
      router.push(`/projects/${created.id}?tab=setup`);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : String(err));
    } finally {
      setCreating(false);
    }
  };

  const handleDelete = async (project: ProjectRecord) => {
    const confirmed =
      typeof window === "undefined" ||
      window.confirm(
        isZh
          ? `确定要删除项目「${project.name}」吗？此操作不可撤销。`
          : `Delete project "${project.name}"? This cannot be undone.`,
      );
    if (!confirmed) return;
    setDeletingId(project.id);
    setErrorMsg(null);
    try {
      const res = await fetch(`/api/projects/${project.id}`, { method: "DELETE" });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail || `HTTP ${res.status}`);
      }
      setProjects((prev) => prev.filter((p) => p.id !== project.id));
      router.refresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div className="mx-auto max-w-5xl px-5 py-5">
      {/* 顶部栏 */}
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-bold text-foreground">
            {isZh ? "无人值守 AI Agent 项目" : "Autonomous AI Agent Projects"}
          </h2>
          <p className="mt-0.5 text-xs text-muted-foreground">
            {isZh
              ? "新建项目 → 输入目标 → AI 索取所需信息 → 人工限定行程与输出 → 启动 24/7 无人值守监控。"
              : "Create a project → define goal → AI requests needed info → review schedule & notifications → run 24/7."}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge
            variant="outline"
            className="h-8 gap-1.5 rounded-full bg-slate-50 px-3 text-[11.5px] font-medium text-slate-600"
            title={
              initialQueue.docker_ready
                ? isZh
                  ? "Docker 沙箱已就绪"
                  : "Docker sandbox ready"
                : isZh
                  ? "未检测到 Docker，使用进程内沙箱"
                  : "Docker not ready, using in-process sandbox"
            }
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                initialQueue.running.length > 0 ? "bg-primary" : "bg-slate-300"
              }`}
            />
            <span>
              {isZh ? "沙箱队列" : "Sandbox"}: {initialQueue.running.length}/
              {initialQueue.max_concurrency}
            </span>
            <span className="text-slate-400">·</span>
            <span>
              {isZh ? "排队" : "queued"} {initialQueue.queued.length}
            </span>
            <span className="text-slate-400">·</span>
            <span className="font-mono text-[10.5px]">{initialQueue.backend}</span>
          </Badge>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={handleRefresh}
            disabled={refreshing}
          >
            <RefreshCw className={refreshing ? "animate-spin" : undefined} />
            {isZh ? "刷新" : "Refresh"}
          </Button>
          <Button type="button" size="sm" onClick={() => setDialogOpen(true)}>
            <Plus />
            {isZh ? "新建项目" : "New Project"}
          </Button>
        </div>
      </div>

      {errorMsg && (
        <div className="mb-4 flex items-center justify-between gap-2 rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          <span>{errorMsg}</span>
          <button
            type="button"
            onClick={() => setErrorMsg(null)}
            className="rounded p-0.5 hover:bg-rose-100"
            aria-label={isZh ? "关闭" : "Dismiss"}
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* 项目卡片网格 */}
      {projects.length === 0 ? (
        <Card className="border-dashed">
          <CardContent className="flex flex-col items-center justify-center px-6 py-16 text-center">
            <div className="mb-3 grid h-11 w-11 place-items-center rounded-xl bg-primary/10 text-primary">
              <Bot className="h-6 w-6" />
            </div>
            <CardTitle className="text-sm">
              {isZh ? "还没有任何 AI 值守项目" : "No AI Agent projects yet"}
            </CardTitle>
            <CardDescription className="mt-1 max-w-md text-xs">
              {isZh
                ? "先创建一个运维值守机器人项目，让 AI 引导你完成信息收集、行程规划与长期监控。"
                : "Create your first ops patrol agent project and let AI guide intake, scheduling, and autonomous monitoring."}
            </CardDescription>
            <Button type="button" size="sm" className="mt-4" onClick={() => setDialogOpen(true)}>
              <Plus />
              {isZh ? "新建第一个项目" : "Create First Project"}
            </Button>
          </CardContent>
        </Card>
      ) : (
        <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2">
          {projects.map((p) => {
            const engine = p.runtime_engine ?? "builtin";
            const knowledgeCount = p.knowledge_mounts?.length ?? 0;
            const pluginCount = p.plugin_mounts?.length ?? 0;
            return (
              <Card
                key={p.id}
                className="group flex flex-col transition hover:border-primary/40 hover:shadow-md"
              >
                <CardHeader className="space-y-2 pb-3">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0 space-y-1.5">
                      <CardTitle className="truncate text-sm">
                        <Link
                          href={`/projects/${p.id}`}
                          className="transition hover:text-primary"
                        >
                          {p.name}
                        </Link>
                      </CardTitle>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Badge
                          variant={STATUS_VARIANT[p.status]}
                          className="text-[10.5px]"
                        >
                          {statusLabel(p.status, isZh)}
                        </Badge>
                        {p.execution_mode === "standby" ? (
                          <Badge
                            variant="outline"
                            className="gap-1 border-emerald-200 bg-emerald-50 text-[10.5px] text-emerald-700"
                            title={isZh ? "守候模式：按需 API 触发" : "Standby: triggered via API"}
                          >
                            <Webhook className="h-3 w-3" />
                            {isZh ? "守候" : "Standby"}
                          </Badge>
                        ) : (
                          <Badge
                            variant="outline"
                            className="gap-1 border-blue-200 bg-blue-50 text-[10.5px] text-blue-700"
                            title={isZh ? "巡查模式：定时主动值守" : "Patrol: scheduled checks"}
                          >
                            <Radio className="h-3 w-3" />
                            {isZh ? "巡查" : "Patrol"}
                          </Badge>
                        )}
                        <Badge
                          variant="outline"
                          className="font-mono text-[10px]"
                          title={`${isZh ? "执行引擎" : "Execution engine"}: ${engineLabel(
                            engine,
                            isZh,
                          )}`}
                        >
                          {engine}
                        </Badge>
                        <Badge
                          variant="secondary"
                          className="gap-1 text-[10.5px]"
                          title={isZh ? "已挂载知识上下文" : "Mounted knowledge"}
                        >
                          <BookOpen className="h-3 w-3" />
                          {knowledgeCount}
                        </Badge>
                        {pluginCount > 0 && (
                          <Badge
                            variant="secondary"
                            className="gap-1 bg-[#eff6ff] text-[10.5px] text-[#1d4ed8]"
                            title={
                              isZh
                                ? `已挂载 ${pluginCount} 个技能插件`
                                : `${pluginCount} mounted skill plugins`
                            }
                          >
                            <Puzzle className="h-3 w-3" />
                            {pluginCount}
                          </Badge>
                        )}
                      </div>
                    </div>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      className="h-7 w-7 shrink-0 text-slate-400 opacity-0 transition hover:bg-rose-50 hover:text-rose-600 group-hover:opacity-100"
                      disabled={deletingId === p.id}
                      onClick={() => void handleDelete(p)}
                      title={isZh ? "删除项目" : "Delete project"}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                </CardHeader>
                <CardContent className="flex flex-1 flex-col justify-between gap-3">
                  <p className="line-clamp-2 min-h-[2rem] text-xs leading-relaxed text-muted-foreground">
                    {p.goal ||
                      (isZh
                        ? "尚未填写项目目标，点击进入配置"
                        : "No goal set yet, click to configure")}
                  </p>
                  <div className="flex items-center justify-between gap-2 border-t border-border pt-2.5 text-[11px] text-muted-foreground">
                    <div className="flex flex-wrap items-center gap-3">
                      <span>
                        {isZh ? "服务" : "Services"}:{" "}
                        <strong className="text-foreground">{p.services_count ?? 0}</strong>
                      </span>
                      {p.plan && (
                        <span>
                          {isZh ? "频率" : "Every"}:{" "}
                          <strong className="text-foreground">
                            {p.plan.interval_minutes}m
                          </strong>
                        </span>
                      )}
                      <span className="inline-flex items-center gap-1">
                        <Clock className="h-3 w-3" />
                        {isZh ? "上次" : "Last"}: {relativeTime(p.last_run_at, isZh)}
                      </span>
                    </div>
                    <Link
                      href={`/projects/${p.id}`}
                      className="inline-flex shrink-0 items-center gap-1 font-semibold text-primary hover:underline"
                    >
                      {p.status === "active" || p.status === "paused"
                        ? isZh
                          ? "进入监控"
                          : "Open"
                        : isZh
                          ? "继续配置"
                          : "Configure"}
                      <ArrowRight className="h-3 w-3" />
                    </Link>
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}

      {/* 新建项目 Dialog */}
      <Dialog open={dialogOpen} onOpenChange={handleOpenChange}>
        <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
          <DialogHeader>
            <DialogTitle>
              {isZh ? "新建 AI 值守项目" : "New AI Patrol Project"}
            </DialogTitle>
            <DialogDescription>
              {isZh
                ? "填写项目名称与目标，选择执行引擎并可预先挂载知识上下文；创建后将进入 AI 引导配置。"
                : "Name the project, describe its goal, pick an execution engine, and optionally mount knowledge before AI-guided setup."}
            </DialogDescription>
          </DialogHeader>

          <form onSubmit={handleCreate} className="space-y-4">
            {formError && (
              <div className="rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
                {formError}
              </div>
            )}

            <div className="space-y-1.5">
              <Label className="text-xs font-semibold">
                {isZh ? "运行模式" : "Execution Mode"}
              </Label>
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
                      onClick={() => setExecutionMode(opt.value)}
                      className={`flex items-start gap-2 rounded-md border px-3 py-2.5 text-left transition ${
                        active
                          ? opt.activeClass
                          : "border-border bg-white text-slate-600 hover:border-slate-300"
                      }`}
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

            <div className="space-y-1.5">
              <Label htmlFor="new-project-name" className="text-xs font-semibold">
                {isZh ? "项目名称" : "Project Name"}
                <span className="ml-1 text-rose-500">*</span>
              </Label>
              <Input
                id="new-project-name"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder={
                  isZh ? "例如：核心用户服务 7x24 值守" : "e.g. Core User Service 24/7 Patrol"
                }
                className="h-9 text-xs"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="new-project-goal" className="text-xs font-semibold">
                {isZh ? "项目目标与职责描述" : "Project Goal & Responsibilities"}
              </Label>
              <Textarea
                id="new-project-goal"
                rows={3}
                value={goal}
                onChange={(e) => setGoal(e.target.value)}
                placeholder={
                  isZh
                    ? "例如：监控内部核心用户服务与订单服务的接口健康、响应延迟、TLS 证书有效期以及基础安全响应头。"
                    : "e.g. Monitor internal user & order APIs for availability, latency, TLS cert expiry, and security headers."
                }
                className="text-xs leading-relaxed"
              />
            </div>

            <div className="space-y-1.5">
              <EngineSelector
                engines={initialEngines}
                value={runtimeEngine}
                onChange={setRuntimeEngine}
                isZh={isZh}
              />
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="min-w-0 space-y-1.5">
                <Label className="flex items-center gap-1.5 text-xs font-semibold">
                  <BookOpen className="h-3.5 w-3.5 text-primary" />
                  {isZh ? "挂载知识上下文（可选）" : "Mounted Knowledge (Optional)"}
                </Label>
                <KnowledgeMountPicker
                  value={knowledgeMounts}
                  onChange={setKnowledgeMounts}
                  compact
                  title={isZh ? "选择要挂载的文件夹 / 笔记" : "Choose folders / notes to mount"}
                />
              </div>
              <div className="min-w-0 space-y-1.5">
                <Label className="flex items-center gap-1.5 text-xs font-semibold">
                  <Puzzle className="h-3.5 w-3.5 text-[#2563eb]" />
                  {isZh ? "挂载插件技能（可选）" : "Mounted Plugin Skills (Optional)"}
                </Label>
                <PluginMountPicker
                  value={pluginMounts}
                  onChange={setPluginMounts}
                  compact
                  title={isZh ? "选择要挂载的技能插件" : "Choose skill plugins to mount"}
                />
              </div>
            </div>

            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => handleOpenChange(false)}
                disabled={creating}
              >
                {isZh ? "取消" : "Cancel"}
              </Button>
              <Button type="submit" size="sm" disabled={creating || !name.trim()}>
                <Plus />
                {creating
                  ? isZh
                    ? "创建中..."
                    : "Creating..."
                  : isZh
                    ? "创建并继续配置"
                    : "Create & Configure"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
