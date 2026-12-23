"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import {
  Activity,
  AlertOctagon,
  AlertTriangle,
  BookOpen,
  Compass,
  History,
  Info,
  ListChecks,
  Loader2,
  Pause,
  Play,
  Radio,
  Search,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { useI18n } from "@/i18n/I18nProvider";
import type {
  Finding,
  Observation,
  ProjectRecord,
  ProjectStatus,
  RunDetail,
  RunSummary,
  RunnerRecord,
  Severity,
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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Switch } from "@/components/ui/switch";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { cn } from "@/lib/utils";
import { engineLabel } from "@/app/components/EngineSelector";
import { ProjectWizard } from "@/app/components/ProjectWizard";

type BadgeVariant = React.ComponentProps<typeof Badge>["variant"];
type ProjectTab = "setup" | "issues" | "explore" | "monitors";

const PROJECT_TABS: ProjectTab[] = ["setup", "issues", "explore", "monitors"];

function isProjectTab(value: string | null): value is ProjectTab {
  return value !== null && (PROJECT_TABS as string[]).includes(value);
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

const SEVERITY_META: Record<
  Severity,
  { variant: BadgeVariant; zh: string; en: string; icon: typeof AlertTriangle }
> = {
  critical: { variant: "destructive", zh: "严重", en: "Critical", icon: AlertOctagon },
  warning: { variant: "warning", zh: "警告", en: "Warning", icon: AlertTriangle },
  info: { variant: "secondary", zh: "提示", en: "Info", icon: Info },
  ok: { variant: "success", zh: "正常", en: "OK", icon: Activity },
};

function SeverityBadge({ severity, isZh }: { severity: Severity; isZh: boolean }) {
  const meta = SEVERITY_META[severity] ?? SEVERITY_META.info;
  const Icon = meta.icon;
  return (
    <Badge variant={meta.variant} className="gap-1 text-[10.5px]">
      <Icon className="h-3 w-3" />
      {isZh ? meta.zh : meta.en}
    </Badge>
  );
}

function formatDateTime(iso: string | null | undefined, isZh: boolean): string {
  if (!iso) return "-";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(isZh ? "zh-CN" : "en-US", { hour12: false });
}

interface ProjectDetailClientProps {
  initialProject: ProjectRecord;
  initialRuns: RunSummary[];
  initialRunDetail: RunDetail | null;
  initialRunners: RunnerRecord[];
}

export function ProjectDetailClient({
  initialProject,
  initialRuns,
  initialRunDetail,
  initialRunners,
}: ProjectDetailClientProps) {
  const router = useRouter();
  const pathname = usePathname() || `/projects/${initialProject.id}`;
  const searchParams = useSearchParams();
  const { locale } = useI18n();
  const isZh = locale === "zh";

  const [project, setProject] = useState<ProjectRecord>(initialProject);
  const [runs, setRuns] = useState<RunSummary[]>(initialRuns);
  const [activeRun, setActiveRun] = useState<RunDetail | null>(initialRunDetail);
  const [runners, setRunners] = useState<RunnerRecord[]>(initialRunners);

  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState<"toggle" | "run" | null>(null);
  const [dryRun, setDryRun] = useState(false);

  // Issues tab filters
  const [searchQuery, setSearchQuery] = useState("");
  const [severityFilter, setSeverityFilter] = useState<"all" | Severity>("all");
  const [selectedFinding, setSelectedFinding] = useState<Finding | null>(null);

  // Monitors tab run inspection
  const [inspectingRunId, setInspectingRunId] = useState<number | null>(null);
  const [inspectedRun, setInspectedRun] = useState<RunDetail | null>(null);
  const [inspectError, setInspectError] = useState<string | null>(null);

  useEffect(() => setProject(initialProject), [initialProject]);
  useEffect(() => setRuns(initialRuns), [initialRuns]);
  useEffect(() => setActiveRun(initialRunDetail), [initialRunDetail]);
  useEffect(() => setRunners(initialRunners), [initialRunners]);

  const tabParam = searchParams.get("tab");
  const resolvedTab: ProjectTab = isProjectTab(tabParam)
    ? tabParam
    : project.plan
      ? "issues"
      : "setup";
  const [tab, setTabState] = useState<ProjectTab>(resolvedTab);

  useEffect(() => {
    setTabState(resolvedTab);
  }, [resolvedTab]);

  const updateTabQuery = useCallback(
    (next: ProjectTab) => {
      const params = new URLSearchParams(searchParams.toString());
      params.set("tab", next);
      router.replace(`${pathname}?${params.toString()}`, { scroll: false });
    },
    [router, pathname, searchParams],
  );

  const handleTabChange = (value: string) => {
    if (!isProjectTab(value)) return;
    setTabState(value);
    updateTabQuery(value);
  };

  const isBusy = Boolean(project.is_running) || busyAction !== null;
  const canActivate = Boolean(project.plan) || project.status === "active";

  const handleToggleActive = async () => {
    setBusyAction("toggle");
    setErrorMsg(null);
    try {
      const endpoint =
        project.status === "active"
          ? `/api/projects/${project.id}/pause`
          : `/api/projects/${project.id}/activate`;
      const res = await fetch(endpoint, { method: "POST" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      if (data.project) setProject(data.project as ProjectRecord);
      router.refresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(null);
    }
  };

  const handleRunNow = async () => {
    if (busyAction !== null) return;
    setBusyAction("run");
    setErrorMsg(null);
    try {
      const res = await fetch(`/api/projects/${project.id}/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ dry_run: dryRun }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      if (data.project) setProject(data.project as ProjectRecord);
      router.refresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(null);
    }
  };

  const handleProjectUpdated = (updated: ProjectRecord, activated?: boolean) => {
    setProject(updated);
    if (activated) {
      setTabState("issues");
      const params = new URLSearchParams(searchParams.toString());
      params.set("tab", "issues");
      router.replace(`${pathname}?${params.toString()}`, { scroll: false });
    }
    router.refresh();
  };

  const handleWizardRunNow = () => {
    setTabState("issues");
    const params = new URLSearchParams(searchParams.toString());
    params.set("tab", "issues");
    router.replace(`${pathname}?${params.toString()}`, { scroll: false });
    void handleRunNow();
  };

  const handleInspectRun = async (runId: number) => {
    setInspectingRunId(runId);
    setInspectError(null);
    setInspectedRun(null);
    try {
      const res = await fetch(`/api/runs/${runId}`, { cache: "no-store" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setInspectedRun((data.run as RunDetail) ?? null);
    } catch (err) {
      setInspectError(err instanceof Error ? err.message : String(err));
    } finally {
      setInspectingRunId(null);
    }
  };

  const handleViewInspectedFindings = () => {
    if (inspectedRun) {
      setActiveRun(inspectedRun);
    }
    setInspectedRun(null);
    setTabState("issues");
    const params = new URLSearchParams(searchParams.toString());
    params.set("tab", "issues");
    router.replace(`${pathname}?${params.toString()}`, { scroll: false });
  };

  const report = activeRun?.report ?? null;
  const findings = report?.findings ?? [];
  const observations = activeRun?.observations ?? [];

  const severityCounts = useMemo(() => {
    const counts: Record<Severity, number> = { critical: 0, warning: 0, info: 0, ok: 0 };
    for (const f of findings) {
      if (f.severity in counts) counts[f.severity] += 1;
    }
    return counts;
  }, [findings]);

  const filteredFindings = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return findings.filter((f) => {
      if (severityFilter !== "all" && f.severity !== severityFilter) return false;
      if (!q) return true;
      return (
        f.title.toLowerCase().includes(q) ||
        f.description.toLowerCase().includes(q) ||
        f.service.toLowerCase().includes(q) ||
        f.category.toLowerCase().includes(q) ||
        f.recommendation.toLowerCase().includes(q)
      );
    });
  }, [findings, searchQuery, severityFilter]);

  const knowledgeMounts = project.knowledge_mounts ?? [];
  const engine = project.runtime_engine ?? "builtin";
  const latestRunId = runs.length > 0 ? runs[0].id : null;

  const severityFilterLabel = (value: "all" | Severity) =>
    value === "all"
      ? isZh
        ? "全部等级"
        : "All severities"
      : isZh
        ? SEVERITY_META[value].zh
        : SEVERITY_META[value].en;

  return (
    <div className="min-h-full bg-white">
      {/* 项目头部控制区 */}
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-border px-5 py-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="truncate text-base font-bold text-foreground">{project.name}</h2>
            <Badge variant={STATUS_VARIANT[project.status]} className="text-[10.5px]">
              {statusLabel(project.status, isZh)}
            </Badge>
            <Badge variant="outline" className="font-mono text-[10px]">
              {engineLabel(engine, isZh)}
            </Badge>
            {project.execution_mode === "standby" ? (
              <Badge
                variant="outline"
                className="gap-1 border-emerald-200 bg-emerald-50 text-[10.5px] text-emerald-700"
              >
                <Radio className="h-3 w-3" />
                {isZh ? "守候" : "Standby"}
              </Badge>
            ) : (
              <Badge
                variant="outline"
                className="gap-1 border-blue-200 bg-blue-50 text-[10.5px] text-blue-700"
              >
                <Radio className="h-3 w-3" />
                {isZh ? "巡查" : "Patrol"}
              </Badge>
            )}
          </div>
          <p className="mt-1 line-clamp-2 max-w-3xl text-xs leading-relaxed text-muted-foreground">
            {project.goal ||
              (isZh ? "尚未填写项目目标，请先在配置页填写。" : "No project goal set yet.")}
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-muted-foreground">
            <span>
              {isZh ? "服务" : "Services"}:{" "}
              <strong className="text-foreground">{project.services_count ?? 0}</strong>
            </span>
            {project.plan && (
              <span>
                {isZh ? "巡查频率" : "Interval"}:{" "}
                <strong className="text-foreground">{project.plan.interval_minutes}m</strong>
              </span>
            )}
            <span>
              {isZh ? "上次巡查" : "Last run"}:{" "}
              <span className="text-foreground">{formatDateTime(project.last_run_at, isZh)}</span>
            </span>
            {project.next_run_at && (
              <span>
                {isZh ? "下次巡查" : "Next run"}:{" "}
                <span className="text-foreground">
                  {formatDateTime(project.next_run_at, isZh)}
                </span>
              </span>
            )}
          </div>
        </div>

        {project.execution_mode !== "standby" && (
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-2 rounded-md border border-border bg-white px-2.5 py-1.5">
            <Switch
              id="project-dry-run"
              checked={dryRun}
              onCheckedChange={setDryRun}
              className="scale-90"
            />
            <Label
              htmlFor="project-dry-run"
              className="cursor-pointer text-xs font-medium text-slate-600"
              title={
                isZh
                  ? "Dry-run 模式下手动巡查不会发送外部告警"
                  : "Dry-run skips external alert notifications"
              }
            >
              {isZh ? "试跑 Dry-run" : "Dry-run"}
            </Label>
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => void handleToggleActive()}
            disabled={isBusy || !canActivate}
          >
            {busyAction === "toggle" ? (
              <Loader2 className="animate-spin" />
            ) : project.status === "active" ? (
              <Pause />
            ) : (
              <Play />
            )}
            {project.status === "active"
              ? isZh
                ? "暂停值守"
                : "Pause"
              : isZh
                ? "启动值守"
                : "Resume"}
          </Button>
          <Button
            type="button"
            size="sm"
            onClick={handleWizardRunNow}
            disabled={isBusy || !project.plan}
            title={project.plan ? undefined : isZh ? "请先完成行程配置" : "Finish setup first"}
          >
            {busyAction === "run" ? <Loader2 className="animate-spin" /> : <Play />}
            {busyAction === "run"
              ? isZh
                ? "巡查中..."
                : "Running..."
              : isZh
                ? "立即巡查"
                : "Run Now"}
          </Button>
        </div>
        )}
      </div>

      {errorMsg && (
        <div className="mx-5 mt-3 flex items-center justify-between gap-2 rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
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

      <Tabs value={tab} onValueChange={handleTabChange} className="px-5 py-4">
        <TabsList className="h-auto flex-wrap">
          <TabsTrigger value="setup" className="gap-1.5 text-xs">
            <SlidersHorizontal className="h-3.5 w-3.5" />
            {isZh ? "AI 引导与行程配置" : "AI Setup & Schedule"}
          </TabsTrigger>
          <TabsTrigger value="issues" className="gap-1.5 text-xs">
            <ListChecks className="h-3.5 w-3.5" />
            {isZh ? "问题" : "Issues"}
            {findings.length > 0 && (
              <Badge variant="secondary" className="ml-0.5 px-1.5 py-0 text-[10px]">
                {findings.length}
              </Badge>
            )}
          </TabsTrigger>
          <TabsTrigger value="explore" className="gap-1.5 text-xs">
            <Compass className="h-3.5 w-3.5" />
            {isZh ? "探索" : "Explore"}
          </TabsTrigger>
          <TabsTrigger value="monitors" className="gap-1.5 text-xs">
            <Radio className="h-3.5 w-3.5" />
            {isZh ? "巡查" : "Monitors"}
          </TabsTrigger>
        </TabsList>

        {/* ==== Setup 配置 ==== */}
        <TabsContent value="setup" className="mt-4">
          <ProjectWizard
            project={project}
            runners={runners}
            onProjectUpdated={handleProjectUpdated}
            onRunNow={handleWizardRunNow}
          />
        </TabsContent>

        {/* ==== Issues 问题列表 ==== */}
        <TabsContent value="issues" className="mt-4 space-y-3">
          {activeRun && (
            <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <Badge variant="outline" className="font-mono text-[10.5px]">
                {isZh ? `第 #${activeRun.id} 轮` : `Run #${activeRun.id}`}
              </Badge>
              <span>{formatDateTime(activeRun.created_at, isZh)}</span>
              <span className="inline-flex items-center gap-1">
                {isZh ? "综合等级" : "Overall"}:
                <SeverityBadge severity={activeRun.overall_severity} isZh={isZh} />
              </span>
              {activeRun.executive_summary && (
                <span className="line-clamp-1 max-w-xl">{activeRun.executive_summary}</span>
              )}
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2">
            <div className="relative w-full max-w-sm">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
              <Input
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder={
                  isZh
                    ? "搜索异常标题、服务名、安全问题或 AI 建议..."
                    : "Search findings, services, issues or recommendations..."
                }
                className="h-9 pl-8 text-xs"
              />
            </div>
            <Select
              value={severityFilter}
              onValueChange={(v) => setSeverityFilter(v as "all" | Severity)}
            >
              <SelectTrigger className="h-9 w-[150px] text-xs">
                <SelectValue>{severityFilterLabel(severityFilter)}</SelectValue>
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all" className="text-xs">
                  {severityFilterLabel("all")}
                </SelectItem>
                <SelectItem value="critical" className="text-xs">
                  {severityFilterLabel("critical")}
                </SelectItem>
                <SelectItem value="warning" className="text-xs">
                  {severityFilterLabel("warning")}
                </SelectItem>
                <SelectItem value="info" className="text-xs">
                  {severityFilterLabel("info")}
                </SelectItem>
                <SelectItem value="ok" className="text-xs">
                  {severityFilterLabel("ok")}
                </SelectItem>
              </SelectContent>
            </Select>
            {(searchQuery || severityFilter !== "all") && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-9 text-xs"
                onClick={() => {
                  setSearchQuery("");
                  setSeverityFilter("all");
                }}
              >
                <X />
                {isZh ? "重置" : "Reset"}
              </Button>
            )}
          </div>

          {!activeRun ? (
            <Card className="border-dashed">
              <CardContent className="flex flex-col items-center gap-2 py-12 text-center">
                <ListChecks className="h-6 w-6 text-muted-foreground" />
                <CardTitle className="text-sm">
                  {isZh ? "暂无巡查结果" : "No patrol results yet"}
                </CardTitle>
                <CardDescription className="text-xs">
                  {isZh
                    ? "完成行程配置并启动值守后，点击「立即巡查」生成首轮 AI 研判结果。"
                    : "Finish setup and start the project, then click Run Now to generate the first AI report."}
                </CardDescription>
              </CardContent>
            </Card>
          ) : (
            <Card>
              <CardContent className="p-0">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead className="w-[110px]">{isZh ? "等级" : "Severity"}</TableHead>
                      <TableHead className="w-[100px]">
                        {isZh ? "分类" : "Category"}
                      </TableHead>
                      <TableHead className="w-[160px]">
                        {isZh ? "目标服务" : "Target"}
                      </TableHead>
                      <TableHead>{isZh ? "问题描述" : "Message"}</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {filteredFindings.length === 0 ? (
                      <TableRow>
                        <TableCell
                          colSpan={4}
                          className="py-10 text-center text-xs text-muted-foreground"
                        >
                          {findings.length === 0
                            ? isZh
                              ? "本轮巡查未发现问题。"
                              : "No findings in this run."
                            : isZh
                              ? "当前筛选条件下没有问题。"
                              : "No findings match the current filters."}
                        </TableCell>
                      </TableRow>
                    ) : (
                      filteredFindings.map((f, idx) => (
                        <TableRow
                          key={`${f.service}-${f.title}-${idx}`}
                          className="cursor-pointer"
                          onClick={() => setSelectedFinding(f)}
                        >
                          <TableCell>
                            <SeverityBadge severity={f.severity} isZh={isZh} />
                          </TableCell>
                          <TableCell>
                            <Badge variant="outline" className="text-[10.5px]">
                              {f.category === "health"
                                ? isZh
                                  ? "健康"
                                  : "Health"
                                : isZh
                                  ? "安全"
                                  : "Security"}
                            </Badge>
                          </TableCell>
                          <TableCell className="font-mono text-xs">{f.service}</TableCell>
                          <TableCell>
                            <div className="text-xs font-semibold text-foreground">
                              {f.title}
                            </div>
                            <div className="mt-0.5 line-clamp-1 text-xs text-muted-foreground">
                              {f.description}
                            </div>
                          </TableCell>
                        </TableRow>
                      ))
                    )}
                  </TableBody>
                </Table>
              </CardContent>
            </Card>
          )}
        </TabsContent>

        {/* ==== Explore 概览 ==== */}
        <TabsContent value="explore" className="mt-4 space-y-4">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Card>
              <CardHeader className="p-4 pb-1">
                <CardDescription className="text-[11px] font-medium">
                  {isZh ? "问题总数" : "Total Findings"}
                </CardDescription>
              </CardHeader>
              <CardContent className="p-4 pt-1">
                <div className="text-2xl font-bold text-foreground">{findings.length}</div>
              </CardContent>
            </Card>
            <Card>
              <CardHeader className="p-4 pb-1">
                <CardDescription className="text-[11px] font-medium">
                  {isZh ? "严重" : "Critical"}
                </CardDescription>
              </CardHeader>
              <CardContent className="p-4 pt-1">
                <div className="text-2xl font-bold text-rose-600">
                  {severityCounts.critical}
                </div>
              </CardContent>
            </Card>
            <Card>
              <CardHeader className="p-4 pb-1">
                <CardDescription className="text-[11px] font-medium">
                  {isZh ? "警告" : "Warning"}
                </CardDescription>
              </CardHeader>
              <CardContent className="p-4 pt-1">
                <div className="text-2xl font-bold text-amber-600">
                  {severityCounts.warning}
                </div>
              </CardContent>
            </Card>
            <Card>
              <CardHeader className="p-4 pb-1">
                <CardDescription className="text-[11px] font-medium">
                  {isZh ? "提示" : "Info"}
                </CardDescription>
              </CardHeader>
              <CardContent className="p-4 pt-1">
                <div className="text-2xl font-bold text-slate-600">{severityCounts.info}</div>
              </CardContent>
            </Card>
          </div>

          <Card>
            <CardHeader className="p-4 pb-2">
              <CardTitle className="flex items-center gap-1.5 text-xs font-semibold">
                <BookOpen className="h-3.5 w-3.5 text-primary" />
                {isZh ? "已挂载知识上下文" : "Mounted Knowledge"}
              </CardTitle>
            </CardHeader>
            <CardContent className="flex flex-wrap items-center gap-1.5 p-4 pt-1">
              {knowledgeMounts.length === 0 ? (
                <span className="text-xs text-muted-foreground">
                  {isZh ? "尚未挂载知识文件夹或笔记。" : "No knowledge mounted yet."}
                </span>
              ) : (
                knowledgeMounts.map((m) => (
                  <Badge key={m} variant="secondary" className="font-mono text-[10.5px]">
                    {m}
                  </Badge>
                ))
              )}
              <Separator orientation="vertical" className="mx-1 h-4" />
              <span className="text-[11px] text-muted-foreground">
                {isZh ? "执行引擎" : "Engine"}:
              </span>
              <Badge variant="outline" className="text-[10.5px]">
                {engineLabel(engine, isZh)}
              </Badge>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="p-4 pb-2">
              <CardTitle className="text-xs font-semibold">
                {isZh ? "观测数据" : "Observations"}
              </CardTitle>
              <CardDescription className="text-[11.5px]">
                {isZh
                  ? `最新一轮共采集 ${observations.length} 项健康与安全观测。`
                  : `${observations.length} health & security checks collected in the latest run.`}
              </CardDescription>
            </CardHeader>
            <CardContent className="p-0">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>{isZh ? "服务" : "Service"}</TableHead>
                    <TableHead>{isZh ? "分类" : "Category"}</TableHead>
                    <TableHead>{isZh ? "检查项" : "Check"}</TableHead>
                    <TableHead>{isZh ? "结果" : "Result"}</TableHead>
                    <TableHead>{isZh ? "摘要" : "Summary"}</TableHead>
                    <TableHead>{isZh ? "采集时间" : "Collected"}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {observations.length === 0 ? (
                    <TableRow>
                      <TableCell
                        colSpan={6}
                        className="py-10 text-center text-xs text-muted-foreground"
                      >
                        {isZh ? "暂无观测数据。" : "No observations yet."}
                      </TableCell>
                    </TableRow>
                  ) : (
                    observations.map((obs: Observation, idx: number) => (
                      <TableRow key={`${obs.service}-${obs.check_name}-${idx}`}>
                        <TableCell className="font-mono text-xs">{obs.service}</TableCell>
                        <TableCell>
                          <Badge variant="outline" className="text-[10.5px]">
                            {obs.category === "health"
                              ? isZh
                                ? "健康"
                                : "Health"
                              : isZh
                                ? "安全"
                                : "Security"}
                          </Badge>
                        </TableCell>
                        <TableCell className="text-xs">{obs.check_name}</TableCell>
                        <TableCell>
                          {obs.passed ? (
                            <Badge variant="success" className="text-[10.5px]">
                              {isZh ? "通过" : "Passed"}
                            </Badge>
                          ) : (
                            <SeverityBadge severity={obs.severity_hint} isZh={isZh} />
                          )}
                        </TableCell>
                        <TableCell className="max-w-sm text-xs text-muted-foreground">
                          <span className="line-clamp-2">{obs.summary}</span>
                        </TableCell>
                        <TableCell className="whitespace-nowrap text-[11px] text-muted-foreground">
                          {formatDateTime(obs.collected_at, isZh)}
                        </TableCell>
                      </TableRow>
                    ))
                  )}
                </TableBody>
              </Table>
            </CardContent>
          </Card>
        </TabsContent>

        {/* ==== Monitors 巡查记录 ==== */}
        <TabsContent value="monitors" className="mt-4 space-y-3">
          <Card>
            <CardHeader className="p-4 pb-2">
              <CardTitle className="flex items-center gap-1.5 text-xs font-semibold">
                <History className="h-3.5 w-3.5 text-primary" />
                {isZh ? "最近巡查记录" : "Recent Patrol Runs"}
              </CardTitle>
              <CardDescription className="text-[11.5px]">
                {isZh
                  ? "点击任意一行查看该轮巡查的详细报告。"
                  : "Click a row to inspect that patrol run in detail."}
              </CardDescription>
            </CardHeader>
            <CardContent className="p-0">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-[90px]">
                      {isZh ? "巡查编号" : "Run ID"}
                    </TableHead>
                    <TableHead className="w-[180px]">
                      {isZh ? "执行时间" : "Timestamp"}
                    </TableHead>
                    <TableHead className="w-[110px]">
                      {isZh ? "综合等级" : "Severity"}
                    </TableHead>
                    <TableHead className="w-[100px]">
                      {isZh ? "问题数" : "Findings"}
                    </TableHead>
                    <TableHead>{isZh ? "AI 研判摘要" : "Executive Summary"}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {runs.length === 0 ? (
                    <TableRow>
                      <TableCell
                        colSpan={5}
                        className="py-10 text-center text-xs text-muted-foreground"
                      >
                        {isZh ? "暂无历史巡查记录。" : "No patrol runs recorded yet."}
                      </TableCell>
                    </TableRow>
                  ) : (
                    runs.map((run) => (
                      <TableRow
                        key={run.id}
                        className="cursor-pointer"
                        onClick={() => void handleInspectRun(run.id)}
                      >
                        <TableCell>
                          <span className="inline-flex items-center gap-1.5 font-mono text-xs font-semibold text-primary">
                            #{run.id}
                            {run.id === latestRunId && (
                              <Badge variant="success" className="px-1.5 py-0 text-[9.5px]">
                                {isZh ? "最新" : "Latest"}
                              </Badge>
                            )}
                            {inspectingRunId === run.id && (
                              <Loader2 className="h-3 w-3 animate-spin text-muted-foreground" />
                            )}
                          </span>
                        </TableCell>
                        <TableCell className="whitespace-nowrap text-xs text-muted-foreground">
                          {formatDateTime(run.created_at, isZh)}
                        </TableCell>
                        <TableCell>
                          <SeverityBadge severity={run.overall_severity} isZh={isZh} />
                        </TableCell>
                        <TableCell className="text-xs font-semibold">
                          {run.findings_count}
                        </TableCell>
                        <TableCell className="max-w-md text-xs text-muted-foreground">
                          <span className="line-clamp-1">{run.executive_summary || "-"}</span>
                        </TableCell>
                      </TableRow>
                    ))
                  )}
                </TableBody>
              </Table>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>

      {/* 问题详情 Dialog */}
      <Dialog
        open={selectedFinding !== null}
        onOpenChange={(open) => {
          if (!open) setSelectedFinding(null);
        }}
      >
        <DialogContent className="max-h-[85vh] max-w-2xl overflow-y-auto">
          {selectedFinding && (
            <>
              <DialogHeader>
                <div className="flex flex-wrap items-center gap-1.5">
                  <SeverityBadge severity={selectedFinding.severity} isZh={isZh} />
                  <Badge variant="outline" className="text-[10.5px]">
                    {selectedFinding.category === "health"
                      ? isZh
                        ? "健康"
                        : "Health"
                      : isZh
                        ? "安全"
                        : "Security"}
                  </Badge>
                  <Badge variant="secondary" className="font-mono text-[10.5px]">
                    {selectedFinding.service}
                  </Badge>
                </div>
                <DialogTitle className="text-base leading-snug">
                  {selectedFinding.title}
                </DialogTitle>
                <DialogDescription className="text-xs leading-relaxed">
                  {selectedFinding.description}
                </DialogDescription>
              </DialogHeader>

              <Separator />

              <div className="space-y-2">
                <h4 className="text-xs font-semibold text-foreground">
                  {isZh ? "证据" : "Evidence"}
                </h4>
                {selectedFinding.evidence.length === 0 ? (
                  <p className="text-xs text-muted-foreground">
                    {isZh ? "无附加证据。" : "No evidence attached."}
                  </p>
                ) : (
                  <ul className="space-y-1 rounded-md border border-border bg-slate-50 p-3 text-xs text-slate-700">
                    {selectedFinding.evidence.map((ev, idx) => (
                      <li key={idx} className="flex gap-2">
                        <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-primary" />
                        <span className="break-all font-mono text-[11px]">{ev}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="space-y-2">
                <h4 className="text-xs font-semibold text-foreground">
                  {isZh ? "AI 建议修复方案" : "Suggested Fix"}
                </h4>
                <div
                  className={cn(
                    "whitespace-pre-wrap rounded-md border border-blue-200 bg-blue-50 p-3 text-xs leading-relaxed text-slate-700",
                  )}
                >
                  {selectedFinding.recommendation ||
                    (isZh ? "暂无建议。" : "No recommendation provided.")}
                </div>
              </div>

              <DialogFooter>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setSelectedFinding(null)}
                >
                  {isZh ? "关闭" : "Close"}
                </Button>
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>

      {/* 巡查记录详情 Dialog */}
      <Dialog
        open={inspectingRunId !== null || inspectedRun !== null || inspectError !== null}
        onOpenChange={(open) => {
          if (!open) {
            setInspectedRun(null);
            setInspectError(null);
            setInspectingRunId(null);
          }
        }}
      >
        <DialogContent className="max-h-[85vh] max-w-2xl overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="text-base">
              {inspectedRun
                ? isZh
                  ? `第 #${inspectedRun.id} 轮巡查详情`
                  : `Run #${inspectedRun.id} Details`
                : isZh
                  ? "加载巡查详情..."
                  : "Loading run details..."}
            </DialogTitle>
            {inspectedRun && (
              <DialogDescription className="text-xs">
                {formatDateTime(inspectedRun.created_at, isZh)} ·{" "}
                {isZh ? "问题数" : "Findings"}: {inspectedRun.findings_count}
              </DialogDescription>
            )}
          </DialogHeader>

          {inspectError && (
            <div className="rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              {inspectError}
            </div>
          )}

          {inspectingRunId !== null && !inspectedRun && !inspectError && (
            <div className="flex items-center justify-center gap-2 py-8 text-xs text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" />
              {isZh ? "正在加载..." : "Loading..."}
            </div>
          )}

          {inspectedRun && (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <SeverityBadge severity={inspectedRun.overall_severity} isZh={isZh} />
                <Badge variant="outline" className="text-[10.5px]">
                  {inspectedRun.patrol_name}
                </Badge>
                <Badge variant="secondary" className="text-[10.5px]">
                  {isZh
                    ? `${inspectedRun.observations.length} 项观测`
                    : `${inspectedRun.observations.length} observations`}
                </Badge>
              </div>

              <Separator />

              <div className="space-y-2">
                <h4 className="text-xs font-semibold text-foreground">
                  {isZh ? "AI 研判摘要" : "AI Executive Summary"}
                </h4>
                <p className="rounded-md border border-blue-200 bg-blue-50 p-3 text-xs leading-relaxed text-slate-700">
                  {inspectedRun.executive_summary ||
                    (isZh ? "暂无报告摘要" : "No summary available")}
                </p>
              </div>

              {(inspectedRun.report?.findings.length ?? 0) > 0 && (
                <div className="space-y-2">
                  <h4 className="text-xs font-semibold text-foreground">
                    {isZh ? "发现的问题" : "Findings"}
                  </h4>
                  <div className="space-y-1.5">
                    {inspectedRun.report?.findings.map((f, idx) => (
                      <div
                        key={`${f.service}-${f.title}-${idx}`}
                        className="flex items-start justify-between gap-2 rounded-md border border-border px-3 py-2"
                      >
                        <div className="min-w-0">
                          <div className="text-xs font-semibold text-foreground">
                            {f.title}
                          </div>
                          <div className="mt-0.5 font-mono text-[11px] text-muted-foreground">
                            {f.service} · {f.category}
                          </div>
                        </div>
                        <SeverityBadge severity={f.severity} isZh={isZh} />
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <DialogFooter>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setInspectedRun(null);
                    setInspectError(null);
                  }}
                >
                  {isZh ? "关闭" : "Close"}
                </Button>
                <Button type="button" size="sm" onClick={handleViewInspectedFindings}>
                  <ListChecks />
                  {isZh ? "查看问题明细" : "View Findings"}
                </Button>
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
