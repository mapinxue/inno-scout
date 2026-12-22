"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import {
  AlertTriangle,
  ArrowRight,
  ArrowUpDown,
  Bot,
  CheckCircle2,
  ChevronDown,
  Plus,
  Search,
  ShieldCheck,
  Sparkles,
  Trash2,
  User as UserIcon,
  X,
} from "lucide-react";
import { useI18n } from "@/i18n/I18nProvider";
import type { Locale, MessageKey } from "@/i18n/messages";
import { EngineSelector, engineLabel } from "./EngineSelector";
import { KnowledgeMountPicker } from "./KnowledgeMountPicker";
import { KnowledgeView } from "./KnowledgeView";
import { PluginsView } from "./PluginsView";
import { ProjectWizard } from "./ProjectWizard";
import { RunnersView } from "./RunnersView";
import { SecurityModal } from "./SecurityModal";
import { IssueView, RailSection, SentryShell } from "./SentryShell";
import { UsersView } from "./UsersView";
import type {
  CheckCategory,
  EngineInfo,
  Finding,
  ManagedUser,
  Observation,
  PluginRecord,
  ProjectRecord,
  RunDetail,
  RunSummary,
  RunnerRecord,
  RuntimeEngine,
  RuntimeEnvStatus,
  SandboxQueueStatus,
  Severity,
} from "@/types/patrol";

const SEVERITY_RANK: Record<Severity, number> = {
  ok: 0,
  info: 1,
  warning: 2,
  critical: 3,
};

function formatTime(iso: string | null | undefined, locale: Locale): string {
  if (!iso) return "-";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(locale === "zh" ? "zh-CN" : "en-US", { hour12: false });
}

function hashSeed(input: string): number {
  let h = 2166136261;
  for (let i = 0; i < input.length; i += 1) {
    h ^= input.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return Math.abs(h);
}

function TrendSparkline({
  seedKey,
  severity,
  maxCount,
  statusLabel,
}: {
  seedKey: string;
  severity: Severity;
  maxCount: number;
  statusLabel: string;
}) {
  const seed = hashSeed(seedKey);
  const bars = Array.from({ length: 14 }, (_, idx) => {
    const v = ((seed >> (idx % 12)) + idx * 7) % 10;
    return severity === "critical"
      ? 3 + (v % 12)
      : severity === "warning"
        ? 2 + (v % 9)
        : 1 + (v % 5);
  });

  return (
    <div className="w-[104px]">
      <div className="flex items-end justify-between gap-1">
        <svg viewBox="0 0 84 18" className="h-[18px] w-[84px] overflow-visible">
          <line x1="0" y1="1" x2="84" y2="1" stroke="#eceaf2" strokeDasharray="2 2" strokeWidth="1" />
          <line x1="0" y1="17" x2="84" y2="17" stroke="#dfdce8" strokeWidth="1" />
          {bars.map((h, i) => (
            <rect
              key={i}
              x={i * 6}
              y={17 - h}
              width="3.5"
              height={h}
              rx="0.7"
              fill={severity === "critical" && i > 10 ? "#60a5fa" : "#cbc6d8"}
            />
          ))}
        </svg>
        <span className="text-[10px] leading-none text-[#8b829c]">{maxCount}</span>
      </div>
      <div className="mt-1 text-[10.5px] leading-none text-[#6e6580]">{statusLabel}</div>
    </div>
  );
}

function PriorityPill({ severity }: { severity: Severity }) {
  const level = severity === "critical" ? 3 : severity === "warning" ? 2 : 1;
  const activeColor =
    severity === "critical" ? "#e5484d" : severity === "warning" ? "#e59400" : "#7c728f";

  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-[#e3e0ec] bg-[#faf9fc] px-2 py-0.5 text-[11px] text-[#6e6580]">
      <svg viewBox="0 0 12 12" className="h-3 w-3">
        <rect x="1" y="7" width="2.2" height="4" rx="0.5" fill={level >= 1 ? activeColor : "#d8d4e3"} />
        <rect x="4.8" y="4.5" width="2.2" height="6.5" rx="0.5" fill={level >= 2 ? activeColor : "#d8d4e3"} />
        <rect x="8.6" y="2" width="2.2" height="9" rx="0.5" fill={level >= 3 ? activeColor : "#d8d4e3"} />
      </svg>
      <ChevronDown className="h-2.5 w-2.5 text-[#9c94ad]" />
    </span>
  );
}

function OwnerAvatar({ owner }: { owner: string }) {
  const colors = ["#7c3aed", "#2563eb", "#16a34a", "#ea580c", "#db2777"];
  const bg = colors[hashSeed(owner || "unassigned") % colors.length];
  const letter = (owner || "?").slice(0, 1).toUpperCase();

  return (
    <span
      className="inline-flex items-center gap-1 rounded-full border border-[#e3e0ec] bg-white px-1.5 py-0.5 text-[11px] text-[#6e6580]"
      title={owner}
    >
      {owner && owner !== "unassigned" ? (
        <span
          className="grid h-4 w-4 place-items-center rounded-full text-[9px] font-bold text-white"
          style={{ backgroundColor: bg }}
        >
          {letter}
        </span>
      ) : (
        <span className="grid h-4 w-4 place-items-center rounded-full bg-[#efedf5] text-[#8b829c]">
          <UserIcon className="h-2.5 w-2.5" />
        </span>
      )}
      <ChevronDown className="h-2.5 w-2.5 text-[#9c94ad]" />
    </span>
  );
}

export function PatrolDashboard() {
  const router = useRouter();
  const { locale, t } = useI18n();
  const isZh = locale === "zh";

  const [railSection, setRailSection] = useState<RailSection>("projects");
  const [issueView, setIssueView] = useState<IssueView>("feed");
  const [user, setUser] = useState<{
    id: number;
    username: string;
    role: string;
    display_name?: string;
    totp_enabled: boolean;
  } | null>(null);
  const [managedUsers, setManagedUsers] = useState<ManagedUser[]>([]);
  const [analyzerMeta, setAnalyzerMeta] = useState<{ name: string; mock: boolean }>({
    name: "-",
    mock: false,
  });

  // 项目、Runner 与插件状态
  const [projects, setProjects] = useState<ProjectRecord[]>([]);
  const [runners, setRunners] = useState<RunnerRecord[]>([]);
  const [plugins, setPlugins] = useState<PluginRecord[]>([]);
  const [runtimeEnv, setRuntimeEnv] = useState<RuntimeEnvStatus | null>(null);
  const [engines, setEngines] = useState<EngineInfo[]>([]);
  const [sandboxQueue, setSandboxQueue] = useState<SandboxQueueStatus | null>(null);
  const [activeProjectId, setActiveProjectId] = useState<number | null>(null);
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [newProjName, setNewProjName] = useState("");
  const [newProjGoal, setNewProjGoal] = useState("");
  const [newProjMounts, setNewProjMounts] = useState<string[]>([]);
  const [newProjEngine, setNewProjEngine] = useState<RuntimeEngine>("builtin");
  const [creatingProject, setCreatingProject] = useState(false);

  // 当前项目巡查数据
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [activeRun, setActiveRun] = useState<RunDetail | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<number | null>(null);
  const [selectedFinding, setSelectedFinding] = useState<Finding | null>(null);

  // 弹窗状态
  const [showAccountModal, setShowAccountModal] = useState(false);
  const [showSettingsModal, setShowSettingsModal] = useState(false);
  const [showAiModal, setShowAiModal] = useState(false);

  // Sentry 风格筛选状态
  const [serviceFilter, setServiceFilter] = useState<string>("all");
  const [categoryFilter, setCategoryFilter] = useState<"all" | CheckCategory>("all");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [onlyUnresolved, setOnlyUnresolved] = useState<boolean>(true);
  const [sortBy, setSortBy] = useState<"recommended" | "severity" | "service">("recommended");
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());

  const [dryRunToggle, setDryRunToggle] = useState(false);
  const [triggering, setTriggering] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const activeProject = useMemo(
    () => projects.find((p) => p.id === activeProjectId) ?? null,
    [projects, activeProjectId],
  );

  const relativeTime = useCallback(
    (iso?: string | null): string => {
      if (!iso) return "-";
      const ts = new Date(iso).getTime();
      if (Number.isNaN(ts)) return "-";
      const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
      if (diffSec < 60) return t("time.secondsAgo", { n: diffSec });
      const diffMin = Math.floor(diffSec / 60);
      if (diffMin < 60) return t("time.minutesAgo", { n: diffMin });
      const diffHr = Math.floor(diffMin / 60);
      if (diffHr < 24) return t("time.hoursAgo", { n: diffHr });
      const diffDay = Math.floor(diffHr / 24);
      return t("time.daysAgo", { n: diffDay });
    },
    [t],
  );

  const loadProjects = useCallback(async () => {
    try {
      const [meRes, projRes, runnerRes, pluginRes] = await Promise.all([
        fetch("/api/auth/me", { cache: "no-store" }),
        fetch("/api/projects", { cache: "no-store" }),
        fetch("/api/runners", { cache: "no-store" }),
        fetch("/api/plugins", { cache: "no-store" }),
      ]);

      if (meRes.status === 401 || projRes.status === 401) {
        router.replace("/login");
        return;
      }
      if (!projRes.ok) {
        throw new Error(t("err.backend", { a: meRes.status, b: projRes.status }));
      }

      if (meRes.ok) {
        const meData = await meRes.json();
        const currentUser = meData.user ?? null;
        setUser(currentUser);
        if (currentUser?.role === "admin") {
          const usersRes = await fetch("/api/users", { cache: "no-store" });
          if (usersRes.ok) {
            const usersData = await usersRes.json();
            setManagedUsers(usersData.users || []);
          }
        }
      }

      const data = await projRes.json();
      setProjects(data.projects || []);
      setAnalyzerMeta({
        name: data.analyzer_name || "-",
        mock: Boolean(data.mock_ai),
      });
      if (runnerRes.ok) {
        const runnerData = await runnerRes.json();
        setRunners(runnerData.runners || []);
      }
      if (pluginRes.ok) {
        const pluginData = await pluginRes.json();
        setPlugins(pluginData.plugins || []);
        setRuntimeEnv(pluginData.runtime_env ?? null);
      }

      const queueRes = await fetch("/api/sandbox/queue", { cache: "no-store" });
      if (queueRes.ok) {
        const queueData = await queueRes.json();
        setSandboxQueue(queueData as SandboxQueueStatus);
      }
    } catch (err) {
      setErrorMsg(
        t("err.connect", { msg: err instanceof Error ? err.message : String(err) }),
      );
    }
  }, [router, t]);

  const loadProjectRuns = useCallback(
    async (projectId: number, keepRunId: number | null = selectedRunId) => {
      try {
        const [runsRes, latestRes] = await Promise.all([
          fetch(`/api/projects/${projectId}/runs?limit=20`, { cache: "no-store" }),
          keepRunId === null
            ? fetch(`/api/projects/${projectId}/runs/latest`, { cache: "no-store" })
            : Promise.resolve(null),
        ]);
        if (runsRes.status === 401) {
          router.replace("/login");
          return;
        }
        if (runsRes.ok) {
          const runsData = await runsRes.json();
          setRuns(runsData.runs || []);
        }
        if (latestRes && latestRes.ok) {
          const latestData = await latestRes.json();
          setActiveRun(latestData.run ?? null);
        }
      } catch (err) {
        setErrorMsg(
          t("err.connect", { msg: err instanceof Error ? err.message : String(err) }),
        );
      }
    },
    [router, selectedRunId, t],
  );

  useEffect(() => {
    void loadProjects();
    const loadEngines = async () => {
      try {
        const res = await fetch("/api/engines", { cache: "no-store" });
        if (!res.ok) return;
        const data = await res.json();
        setEngines(data.engines || []);
      } catch {
        // 引擎探测失败时保留默认选项
      }
    };
    void loadEngines();
    const timer = setInterval(() => {
      void loadProjects();
    }, 15000);
    return () => clearInterval(timer);
  }, [loadProjects]);

  useEffect(() => {
    if (activeProjectId !== null) {
      void loadProjectRuns(activeProjectId);
    } else {
      setRuns([]);
      setActiveRun(null);
    }
  }, [activeProjectId, loadProjectRuns]);

  const handleLogout = async () => {
    await fetch("/api/auth/logout", { method: "POST" }).catch(() => {});
    router.replace("/login");
    router.refresh();
  };

  const handleEnterProject = (proj: ProjectRecord) => {
    setActiveProjectId(proj.id);
    setSelectedRunId(null);
    setServiceFilter("all");
    setCategoryFilter("all");
    setSearchQuery("");
    setRailSection("issues");
    if (proj.status === "draft" || proj.status === "intake" || proj.status === "planning") {
      setIssueView("setup");
    } else {
      setIssueView("feed");
    }
  };

  const handleCreateProject = async (e: FormEvent) => {
    e.preventDefault();
    if (!newProjName.trim()) return;
    setCreatingProject(true);
    setErrorMsg(null);
    try {
      const res = await fetch("/api/projects", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: newProjName.trim(),
          role: "ops_patrol",
          goal: newProjGoal.trim(),
          knowledge_mounts: newProjMounts,
          runtime_engine: newProjEngine,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      const created: ProjectRecord = data.project;
      setProjects((prev) => [created, ...prev]);
      setShowCreateModal(false);
      setNewProjName("");
      setNewProjGoal("");
      setNewProjMounts([]);
      setNewProjEngine("builtin");
      handleEnterProject(created);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setCreatingProject(false);
    }
  };

  const handleDeleteProject = async (projectId: number) => {
    try {
      const res = await fetch(`/api/projects/${projectId}`, { method: "DELETE" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setProjects((prev) => prev.filter((p) => p.id !== projectId));
      if (activeProjectId === projectId) {
        setActiveProjectId(null);
        setRailSection("projects");
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const handleToggleProjectActive = async () => {
    if (!activeProject) return;
    setTriggering(true);
    setErrorMsg(null);
    try {
      const endpoint =
        activeProject.status === "active"
          ? `/api/projects/${activeProject.id}/pause`
          : `/api/projects/${activeProject.id}/activate`;
      const res = await fetch(endpoint, { method: "POST" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      const updated: ProjectRecord = data.project;
      setProjects((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
      await loadProjectRuns(updated.id, null);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setTriggering(false);
    }
  };

  const handleTriggerPatrol = async () => {
    if (!activeProject) return;
    setTriggering(true);
    setErrorMsg(null);
    try {
      const res = await fetch(`/api/projects/${activeProject.id}/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ dry_run: dryRunToggle }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      if (data.project) {
        setProjects((prev) => prev.map((p) => (p.id === data.project.id ? data.project : p)));
      }
      setSelectedRunId(null);
      await loadProjectRuns(activeProject.id, null);
    } catch (err) {
      setErrorMsg(
        t("err.trigger", { msg: err instanceof Error ? err.message : String(err) }),
      );
    } finally {
      setTriggering(false);
    }
  };

  const handleSelectRun = async (runId: number) => {
    try {
      setErrorMsg(null);
      const res = await fetch(`/api/runs/${runId}`, { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data: { run: RunDetail } = await res.json();
      setSelectedRunId(runId);
      setActiveRun(data.run);
      setRailSection("issues");
      setIssueView("feed");
    } catch (err) {
      setErrorMsg(
        t("err.loadRun", { id: runId, msg: err instanceof Error ? err.message : String(err) }),
      );
    }
  };

  const report = activeRun?.report ?? null;
  const observations = activeRun?.observations ?? [];
  const findings = report?.findings ?? [];

  const serviceMetaMap = useMemo(() => {
    const list = activeProject?.plan?.patrol_config.services ?? [];
    return new Map(list.map((s) => [s.name, s]));
  }, [activeProject]);

  const filteredFindings = useMemo(() => {
    let list = [...findings];
    if (onlyUnresolved) list = list.filter((f) => f.severity !== "ok");
    if (issueView === "outages") {
      list = list.filter((f) => f.category === "health" || f.severity === "critical");
    } else if (issueView === "security") {
      list = list.filter((f) => f.category === "security");
    } else if (issueView === "warnings") {
      list = list.filter((f) => f.severity === "warning");
    } else if (issueView === "info") {
      list = list.filter((f) => f.severity === "info");
    }

    if (serviceFilter !== "all") list = list.filter((f) => f.service === serviceFilter);
    if (categoryFilter !== "all") list = list.filter((f) => f.category === categoryFilter);
    if (searchQuery.trim()) {
      const q = searchQuery.trim().toLowerCase();
      list = list.filter(
        (f) =>
          f.title.toLowerCase().includes(q) ||
          f.description.toLowerCase().includes(q) ||
          f.service.toLowerCase().includes(q) ||
          f.recommendation.toLowerCase().includes(q),
      );
    }

    if (sortBy === "severity" || sortBy === "recommended") {
      list.sort((a, b) => SEVERITY_RANK[b.severity] - SEVERITY_RANK[a.severity]);
    } else if (sortBy === "service") {
      list.sort((a, b) => a.service.localeCompare(b.service));
    }
    return list;
  }, [findings, onlyUnresolved, issueView, serviceFilter, categoryFilter, searchQuery, sortBy]);

  const serviceGroups = useMemo(() => {
    const map = new Map<string, Observation[]>();
    for (const obs of observations) {
      const list = map.get(obs.service) ?? [];
      list.push(obs);
      map.set(obs.service, list);
    }
    return Array.from(map.entries()).map(([name, items]) => {
      let worst: Severity = "ok";
      for (const it of items) {
        if (SEVERITY_RANK[it.severity_hint] > SEVERITY_RANK[worst]) {
          worst = it.severity_hint;
        }
      }
      const meta = serviceMetaMap.get(name);
      return {
        name,
        owner: items[0]?.owner || meta?.owner || "unassigned",
        baseUrl: meta?.base_url || "",
        worst,
        items,
      };
    });
  }, [observations, serviceMetaMap]);

  const pageTitle = useMemo(() => {
    if (railSection === "projects") return isZh ? "AI 值守项目" : "AI Agent Projects";
    if (railSection === "runners") return isZh ? "Target Runners（执行节点）" : "Target Runners";
    if (railSection === "plugins") return isZh ? "插件管理（Plugins）" : "Plugins";
    if (railSection === "knowledge") return isZh ? "知识管理（Knowledge）" : "Knowledge";
    if (railSection === "users") return isZh ? "用户管理（Users）" : "User Management";
    if (!activeProject) return isZh ? "请选择项目" : "Select a Project";
    if (railSection === "explore") return t("view.exploreTitle");
    if (railSection === "monitors") return t("view.monitorsTitle");
    if (railSection === "dashboards") return t("view.dashboardsTitle");
    if (issueView === "setup") return isZh ? "AI 引导与行程配置" : "AI Setup & Schedule";
    const map: Record<Exclude<IssueView, "setup">, MessageKey> = {
      feed: "view.feed",
      outages: "view.outages",
      security: "view.security",
      warnings: "view.warnings",
      info: "view.info",
      overview: "view.overview",
      recent: "view.recent",
      all: "view.allViews",
    };
    return t(map[issueView] || "view.feed");
  }, [railSection, activeProject, issueView, isZh, t]);

  const isBusy = Boolean(activeProject?.is_running || triggering);

  const toggleSelectAll = () => {
    if (selectedIds.size === filteredFindings.length) {
      setSelectedIds(new Set());
    } else {
      setSelectedIds(new Set(filteredFindings.map((f, i) => `${f.service}-${f.title}-${i}`)));
    }
  };

  const toggleRow = (key: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const trendLabel = (sev: Severity) => {
    if (sev === "critical") return t("trend.escalating");
    if (sev === "warning") return t("trend.ongoing");
    if (sev === "info") return t("trend.new");
    return t("trend.resolved");
  };

  const statusBadge = (status: ProjectRecord["status"]) => {
    const styles: Record<ProjectRecord["status"], string> = {
      draft: "bg-slate-100 text-slate-600",
      intake: "bg-sky-50 text-sky-700",
      planning: "bg-[#eff6ff] text-[#1d4ed8]",
      active: "bg-emerald-50 text-emerald-700",
      paused: "bg-amber-50 text-amber-700",
    };
    const labels: Record<ProjectRecord["status"], string> = isZh
      ? {
          draft: "待输入目标",
          intake: "信息索取中",
          planning: "行程待确认",
          active: "无人值守运行中",
          paused: "已暂停",
        }
      : {
          draft: "Draft",
          intake: "AI Intake",
          planning: "Plan Review",
          active: "Autonomous",
          paused: "Paused",
        };
    return (
      <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${styles[status]}`}>
        {labels[status]}
      </span>
    );
  };

  return (
    <SentryShell
      projects={projects}
      activeProject={activeProject}
      onSelectProject={(proj) => {
        if (proj) handleEnterProject(proj);
        else setRailSection("projects");
      }}
      onOpenNewProject={() => setShowCreateModal(true)}
      railSection={railSection}
      onSelectRail={(sec) => {
        if (
          sec !== "projects" &&
          sec !== "runners" &&
          sec !== "plugins" &&
          sec !== "knowledge" &&
          sec !== "users" &&
          !activeProject &&
          projects.length > 0
        ) {
          handleEnterProject(projects[0]);
          setRailSection(sec);
          return;
        }
        setRailSection(sec);
        if (sec === "issues" && activeProject && activeProject.plan && issueView === "setup") {
          setIssueView("feed");
        }
      }}
      issueView={issueView}
      onSelectIssueView={setIssueView}
      pageTitle={pageTitle}
      isBusy={isBusy}
      dryRun={dryRunToggle}
      onToggleDryRun={() => setDryRunToggle((v) => !v)}
      onTriggerPatrol={() => void handleTriggerPatrol()}
      onToggleProjectActive={() => void handleToggleProjectActive()}
      onOpenAiSummary={() => setShowAiModal(true)}
      username={user?.username ?? "admin"}
      isAdmin={user?.role === "admin"}
      totpEnabled={Boolean(user?.totp_enabled)}
      onOpenAccount={() => setShowAccountModal(true)}
      onOpenSettings={() => setShowSettingsModal(true)}
      onLogout={() => void handleLogout()}
    >
      {errorMsg && (
        <div className="mx-4 mt-3 flex items-center gap-2 rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* === 视图 0: 项目大厅（用户切入入口） === */}
      {railSection === "projects" && (
        <div className="mx-auto max-w-5xl px-5 py-5">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-bold text-[#1d1729]">
                {isZh ? "无人值守 AI Agent 项目" : "Autonomous AI Agent Projects"}
              </h2>
              <p className="mt-0.5 text-xs text-[#6e6580]">
                {isZh
                  ? "新建项目 → 输入目标 → AI 索取所需信息 → 人工限定行程与输出 → 启动 24/7 无人值守监控。"
                  : "Create a project → define goal → AI requests needed info → review schedule & notifications → run 24/7."}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {sandboxQueue && (
                <span
                  className="inline-flex h-8 items-center gap-1.5 rounded-full border border-[#e2dfec] bg-[#faf9fc] px-3 text-[11.5px] font-medium text-[#4b4259]"
                  title={
                    sandboxQueue.docker_ready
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
                      sandboxQueue.running.length > 0
                        ? "bg-emerald-500"
                        : sandboxQueue.queued.length > 0
                          ? "bg-amber-400"
                          : "bg-[#b2abc2]"
                    }`}
                  />
                  <span>
                    {isZh ? "沙箱队列" : "Sandbox queue"}:{" "}
                    <strong className="text-[#1d1729]">
                      {sandboxQueue.running.length}/{sandboxQueue.max_concurrency}
                    </strong>
                  </span>
                  <span className="text-[#b2abc2]">·</span>
                  <span>
                    {isZh ? "排队" : "queued"}{" "}
                    <strong className="text-[#1d1729]">{sandboxQueue.queued.length}</strong>
                  </span>
                  <span className="text-[#b2abc2]">·</span>
                  <span className="font-mono text-[11px] text-[#6e6580]">
                    {sandboxQueue.backend}
                  </span>
                </span>
              )}
              <button
                type="button"
                onClick={() => setShowCreateModal(true)}
                className="inline-flex h-8 items-center gap-1.5 rounded-md bg-[#2563eb] px-3.5 text-xs font-semibold text-white shadow-xs hover:bg-[#1d4ed8]"
              >
                <Plus className="h-3.5 w-3.5" />
                {isZh ? "新建项目" : "New Project"}
              </button>
            </div>
          </div>

          {projects.length === 0 ? (
            <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-[#d9d5e3] bg-[#faf9fc] px-6 py-16 text-center">
              <div className="mb-3 grid h-11 w-11 place-items-center rounded-xl bg-[#eff6ff] text-[#2563eb]">
                <Bot className="h-6 w-6" />
              </div>
              <div className="text-sm font-bold text-[#1d1729]">
                {isZh ? "还没有任何 AI 值守项目" : "No AI Agent projects yet"}
              </div>
              <p className="mt-1 max-w-md text-xs text-[#6e6580]">
                {isZh
                  ? "先创建一个运维值守机器人项目，让 AI 引导你完成信息收集、行程规划与长期监控。"
                  : "Create your first ops patrol agent project and let AI guide intake, scheduling, and autonomous monitoring."}
              </p>
              <button
                type="button"
                onClick={() => setShowCreateModal(true)}
                className="mt-4 inline-flex items-center gap-1.5 rounded-md bg-[#2563eb] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1d4ed8]"
              >
                <Plus className="h-3.5 w-3.5" />
                {isZh ? "新建第一个项目" : "Create First Project"}
              </button>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2">
              {projects.map((p) => (
                <div
                  key={p.id}
                  onClick={() => handleEnterProject(p)}
                  className="group cursor-pointer rounded-lg border border-[#e2dfec] bg-white p-4 transition hover:border-[#93c5fd] hover:shadow-sm"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="truncate text-sm font-bold text-[#1d1729] group-hover:text-[#1d4ed8]">
                          {p.name}
                        </span>
                        {statusBadge(p.status)}
                        <span
                          className="rounded border border-[#e2dfec] bg-[#faf9fc] px-1.5 py-0.5 font-mono text-[10px] font-medium text-[#6e6580]"
                          title={`${isZh ? "执行引擎" : "Execution engine"}: ${engineLabel(
                            p.runtime_engine ?? "builtin",
                            isZh,
                          )}`}
                        >
                          {p.runtime_engine ?? "builtin"}
                        </span>
                      </div>
                      <p className="mt-1 line-clamp-2 text-xs text-[#6e6580]">
                        {p.goal || (isZh ? "尚未填写项目目标，点击进入配置" : "No goal set yet")}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleDeleteProject(p.id);
                      }}
                      className="rounded p-1 text-[#9c94ad] opacity-0 transition hover:bg-rose-50 hover:text-rose-600 group-hover:opacity-100"
                      title={isZh ? "删除项目" : "Delete project"}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>

                  <div className="mt-3.5 flex items-center justify-between border-t border-[#f0eef5] pt-2.5 text-[11px] text-[#6e6580]">
                    <div className="flex items-center gap-3">
                      <span>
                        {isZh ? "服务" : "Services"}: <strong>{p.services_count ?? 0}</strong>
                      </span>
                      {p.plan && (
                        <span>
                          {isZh ? "频率" : "Every"}: <strong>{p.plan.interval_minutes}m</strong>
                        </span>
                      )}
                      {p.last_run_at && (
                        <span>
                          {isZh ? "上次" : "Last"}: {relativeTime(p.last_run_at)}
                        </span>
                      )}
                      {(p.knowledge_mounts?.length ?? 0) > 0 && (
                        <span>
                          {isZh ? "知识" : "Knowledge"}: <strong>{p.knowledge_mounts?.length}</strong>
                        </span>
                      )}
                    </div>
                    <span className="inline-flex items-center gap-1 font-semibold text-[#2563eb]">
                      {p.status === "active" || p.status === "paused"
                        ? isZh
                          ? "进入监控"
                          : "Open"
                        : isZh
                          ? "继续配置"
                          : "Configure"}
                      <ArrowRight className="h-3 w-3" />
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* === 视图 0B: Target Runners 节点管理 === */}
      {railSection === "runners" && (
        <RunnersView runners={runners} onRefresh={() => void loadProjects()} />
      )}

      {/* === 视图 0C: 插件管理系统 === */}
      {railSection === "plugins" && (
        <PluginsView
          plugins={plugins}
          runtimeEnv={runtimeEnv}
          onRefresh={() => void loadProjects()}
        />
      )}

      {/* === 视图 0C3: Obsidian 风格知识管理 === */}
      {railSection === "knowledge" && <KnowledgeView />}

      {/* === 视图 0D: 管理员用户管理系统 === */}
      {railSection === "users" && user?.role === "admin" && (
        <UsersView
          currentUserId={user.id}
          users={managedUsers}
          onRefresh={() => void loadProjects()}
        />
      )}

      {/* === 视图 1A: 项目 AI 引导与行程配置向导 === */}
      {railSection === "issues" && activeProject && issueView === "setup" && (
        <ProjectWizard
          project={activeProject}
          runners={runners}
          onUpdated={(updated, activated) => {
            setProjects((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
            if (activated) {
              setIssueView("feed");
              void loadProjectRuns(updated.id, null);
            }
          }}
        />
      )}

      {/* === 视图 1B: 项目 Sentry Issues Feed === */}
      {railSection === "issues" && activeProject && issueView !== "setup" && (
        <div className="px-4 py-3">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <div className="inline-flex h-[34px] items-center divide-x divide-[#e2dfec] rounded-md border border-[#d9d5e3] bg-white text-[12px] text-[#2b223d]">
              <select
                value={serviceFilter}
                onChange={(e) => setServiceFilter(e.target.value)}
                className="h-full cursor-pointer rounded-l-md bg-transparent px-2.5 pr-6 font-medium outline-none hover:bg-[#faf9fc]"
                aria-label={t("filter.allServices")}
              >
                <option value="all">{t("filter.allServices")}</option>
                {(activeProject.plan?.patrol_config.services ?? []).map((s) => (
                  <option key={s.name} value={s.name}>
                    {s.name}
                  </option>
                ))}
              </select>

              <select
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value as "all" | CheckCategory)}
                className="h-full cursor-pointer bg-transparent px-2.5 pr-6 font-medium outline-none hover:bg-[#faf9fc]"
                aria-label={t("filter.allCategories")}
              >
                <option value="all">{t("filter.allCategories")}</option>
                <option value="health">{t("filter.health")}</option>
                <option value="security">{t("filter.security")}</option>
              </select>

              <select
                value={selectedRunId === null ? "latest" : String(selectedRunId)}
                onChange={(e) => {
                  if (e.target.value === "latest") {
                    setSelectedRunId(null);
                    void loadProjectRuns(activeProject.id, null);
                  } else {
                    void handleSelectRun(Number(e.target.value));
                  }
                }}
                className="h-full cursor-pointer rounded-r-md bg-transparent px-2.5 pr-6 font-medium outline-none hover:bg-[#faf9fc]"
                aria-label={t("filter.latest")}
              >
                <option value="latest">{t("filter.latest")}</option>
                {runs.map((r) => (
                  <option key={r.id} value={String(r.id)}>
                    {t("filter.runPrefix", { id: r.id })}
                  </option>
                ))}
              </select>
            </div>

            <div className="flex h-[34px] min-w-[260px] flex-1 items-center gap-1.5 rounded-md border border-[#d9d5e3] bg-white px-2.5 focus-within:border-[#2563eb]">
              <Search className="h-3.5 w-3.5 shrink-0 text-[#8b829c]" />
              {onlyUnresolved && (
                <span className="inline-flex shrink-0 items-center gap-1 rounded bg-[#eff6ff] px-1.5 py-0.5 text-[11.5px] font-medium text-[#1d4ed8]">
                  <span className="text-[#8b829c]">is</span>:unresolved
                  <button
                    type="button"
                    onClick={() => setOnlyUnresolved(false)}
                    className="ml-0.5 text-[#8b829c] hover:text-[#1d1729]"
                    aria-label="Remove is:unresolved filter"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              )}
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder={t("filter.searchPlaceholder")}
                className="w-full bg-transparent text-[12.5px] text-[#1d1729] placeholder-[#9c94ad] outline-none"
              />
              {(searchQuery || !onlyUnresolved) && (
                <button
                  type="button"
                  onClick={() => {
                    setSearchQuery("");
                    setOnlyUnresolved(true);
                  }}
                  className="text-[#8b829c] hover:text-[#1d1729]"
                  title={t("filter.resetSearch")}
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>

            <div className="inline-flex h-[34px] items-center gap-1 rounded-md border border-[#d9d5e3] bg-white px-2.5 text-[12px] text-[#2b223d]">
              <ArrowUpDown className="h-3.5 w-3.5 text-[#6e6580]" />
              <select
                value={sortBy}
                onChange={(e) => setSortBy(e.target.value as "recommended" | "severity" | "service")}
                className="cursor-pointer bg-transparent font-medium outline-none"
                aria-label="Sort"
              >
                <option value="recommended">{t("filter.sortRecommended")}</option>
                <option value="severity">{t("filter.sortSeverity")}</option>
                <option value="service">{t("filter.sortService")}</option>
              </select>
            </div>

            <button
              type="button"
              disabled={isBusy || !activeProject.plan}
              onClick={() => void handleTriggerPatrol()}
              className="h-[34px] rounded-md bg-[#2563eb] px-3.5 text-[12.5px] font-semibold text-white shadow-xs transition hover:bg-[#1d4ed8] disabled:opacity-60"
            >
              {isBusy ? t("filter.runningBtn") : t("filter.runPatrol")}
            </button>
          </div>

          <div className="overflow-hidden rounded-md border border-[#e2dfec] bg-white">
            <div className="grid grid-cols-[minmax(320px,1fr)_82px_68px_118px_60px_56px_78px_72px] items-center border-b border-[#e6e4ec] bg-[#faf9fc] px-3 py-2 text-[11px] font-semibold text-[#6e6580]">
              <div className="flex items-center gap-2.5">
                <input
                  type="checkbox"
                  checked={filteredFindings.length > 0 && selectedIds.size === filteredFindings.length}
                  onChange={toggleSelectAll}
                  className="h-3.5 w-3.5 rounded border-[#cfcadd] text-[#2563eb]"
                />
                <span>{t("table.issue")}</span>
              </div>
              <div className="text-right">{t("table.lastSeen")}</div>
              <div className="text-right">{t("table.type")}</div>
              <div className="pl-3">
                {t("table.trend")} <span className="ml-1 font-normal text-[#9c94ad]">24h</span>{" "}
                <span className="font-semibold text-[#2b223d]">14d</span>
              </div>
              <div className="text-right">{t("table.events")}</div>
              <div className="text-right">{t("table.checks")}</div>
              <div className="text-center">{t("table.priority")}</div>
              <div className="text-center">{t("table.owner")}</div>
            </div>

            {filteredFindings.length === 0 ? (
              <div className="flex flex-col items-center justify-center gap-2 py-16 text-center">
                <CheckCircle2 className="h-7 w-7 text-emerald-500" />
                <div className="text-sm font-semibold text-[#2b223d]">{t("table.emptyTitle")}</div>
                <div className="text-xs text-[#6e6580]">
                  {report?.executive_summary || t("table.emptyFallback")}
                </div>
              </div>
            ) : (
              <div className="divide-y divide-[#efedf5]">
                {filteredFindings.map((f, idx) => {
                  const rowKey = `${f.service}-${f.title}-${idx}`;
                  const checked = selectedIds.has(rowKey);
                  const meta = serviceMetaMap.get(f.service);
                  const owner = meta?.owner || "sre-team";
                  const svcObsCount = observations.filter((o) => o.service === f.service).length || 1;
                  const eventsCount = Math.max(1, f.evidence.length * 12 + (idx + 1) * 7);

                  const barColor =
                    f.severity === "critical"
                      ? "bg-[#e5484d]"
                      : f.severity === "warning"
                        ? "bg-[#f59e0b]"
                        : f.severity === "info"
                          ? "bg-[#3b82f6]"
                          : "bg-[#22c55e]";

                  const badgeSquareColor =
                    f.category === "security" ? "bg-[#e5484d]" : "bg-[#f59e0b]";

                  return (
                    <div
                      key={rowKey}
                      onClick={() => setSelectedFinding(f)}
                      className={`grid cursor-pointer grid-cols-[minmax(320px,1fr)_82px_68px_118px_60px_56px_78px_72px] items-center px-3 py-2.5 transition hover:bg-[#faf9fc] ${
                        checked ? "bg-[#f0f7ff]" : "bg-white"
                      }`}
                    >
                      <div className="flex min-w-0 items-start gap-2.5 pr-4">
                        <input
                          type="checkbox"
                          checked={checked}
                          onClick={(e) => e.stopPropagation()}
                          onChange={() => toggleRow(rowKey)}
                          className="mt-1 h-3.5 w-3.5 shrink-0 rounded border-[#cfcadd] text-[#2563eb]"
                        />

                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-1.5">
                            <span className="truncate text-[13px] font-semibold text-[#2b223d] hover:underline">
                              {f.service}::{f.title}
                            </span>
                          </div>

                          <div className="mt-0.5 flex items-center gap-1.5">
                            <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-[#2563eb]" />
                            <span className={`h-3 w-[3px] shrink-0 rounded-full ${barColor}`} />
                            <span className="truncate text-[12px] text-[#3e3446]">
                              {f.description}
                            </span>
                          </div>

                          <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-[#6e6580]">
                            <span className="inline-flex items-center gap-1 font-mono font-semibold uppercase tracking-tight text-[#4b4259]">
                              <span className={`inline-block h-2.5 w-2.5 rounded-[2px] ${badgeSquareColor}`} />
                              {f.service.toUpperCase()}-{activeRun?.id ?? 1}
                            </span>
                            {f.severity === "critical" && (
                              <span className="font-semibold text-[#e03e3e]">{t("sev.critical")}</span>
                            )}
                            {f.severity === "warning" && (
                              <span className="font-semibold text-[#d97706]">{t("sev.warning")}</span>
                            )}
                            <span className="truncate font-mono text-[10.5px] text-[#8b829c]">
                              {meta?.base_url || f.evidence[0] || f.category}
                            </span>
                          </div>
                        </div>
                      </div>

                      <div className="text-right text-[12px] text-[#4b4259]">
                        {relativeTime(activeRun?.created_at)}
                      </div>
                      <div className="text-right text-[12px] text-[#4b4259]">
                        {f.category === "health" ? t("cat.health") : t("cat.security")}
                      </div>
                      <div className="pl-3">
                        <TrendSparkline
                          seedKey={`${f.service}-${f.title}`}
                          severity={f.severity}
                          maxCount={eventsCount}
                          statusLabel={trendLabel(f.severity)}
                        />
                      </div>
                      <div className="text-right text-[12.5px] font-medium text-[#2b223d]">
                        {eventsCount}
                      </div>
                      <div className="text-right text-[12.5px] text-[#4b4259]">
                        {svcObsCount}
                      </div>
                      <div className="flex justify-center">
                        <PriorityPill severity={f.severity} />
                      </div>
                      <div className="flex justify-center">
                        <OwnerAvatar owner={owner} />
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}

      {/* === 视图 2: Explore === */}
      {railSection === "explore" && activeProject && (
        <div className="p-4">
          <div className="mb-3 flex items-center justify-between">
            <div className="text-xs text-[#6e6580]">
              {t("explore.summary", {
                services: serviceGroups.length,
                checks: observations.length,
              })}
            </div>
            <button
              type="button"
              disabled={isBusy || !activeProject.plan}
              onClick={() => void handleTriggerPatrol()}
              className="h-8 rounded-md bg-[#2563eb] px-3 text-xs font-semibold text-white hover:bg-[#1d4ed8] disabled:opacity-60"
            >
              {isBusy ? t("filter.runningBtn") : t("filter.runPatrol")}
            </button>
          </div>

          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            {serviceGroups.map((svc) => (
              <div key={svc.name} className="rounded-md border border-[#e2dfec] bg-white p-4">
                <div className="mb-3 flex items-center justify-between border-b border-[#f0eef5] pb-2.5">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-semibold text-[#1d1729]">{svc.name}</span>
                      <span className="rounded bg-[#eff6ff] px-1.5 py-0.5 text-[11px] font-medium text-[#1d4ed8]">
                        {svc.owner}
                      </span>
                    </div>
                    {svc.baseUrl && (
                      <div className="mt-0.5 font-mono text-[11px] text-[#8b829c]">{svc.baseUrl}</div>
                    )}
                  </div>
                  <PriorityPill severity={svc.worst} />
                </div>

                <div className="space-y-2">
                  {svc.items.map((obs, idx) => (
                    <div
                      key={`${obs.check_name}-${idx}`}
                      className="flex items-start justify-between gap-3 rounded border border-[#efedf5] bg-[#faf9fc] px-3 py-2 text-xs"
                    >
                      <div className="min-w-0">
                        <div className="font-medium text-[#2b223d]">{obs.check_name}</div>
                        <div className="mt-0.5 text-[#6e6580]">{obs.summary}</div>
                      </div>
                      <span
                        className={`shrink-0 rounded px-1.5 py-0.5 text-[10.5px] font-semibold uppercase ${
                          obs.passed
                            ? "bg-emerald-50 text-emerald-700"
                            : obs.severity_hint === "critical"
                              ? "bg-rose-50 text-rose-700"
                              : "bg-amber-50 text-amber-700"
                        }`}
                      >
                        {obs.passed ? t("sev.ok") : obs.severity_hint}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* === 视图 3: Monitors === */}
      {railSection === "monitors" && activeProject && (
        <div className="p-4">
          <div className="overflow-hidden rounded-md border border-[#e2dfec] bg-white">
            <div className="grid grid-cols-[90px_140px_100px_1fr_160px] border-b border-[#e6e4ec] bg-[#faf9fc] px-4 py-2 text-[11px] font-semibold text-[#6e6580]">
              <div>{t("monitors.runId")}</div>
              <div>{t("monitors.patrol")}</div>
              <div>{t("monitors.severity")}</div>
              <div>{t("monitors.summary")}</div>
              <div className="text-right">{t("monitors.timestamp")}</div>
            </div>
            <div className="divide-y divide-[#efedf5]">
              {runs.map((r) => (
                <button
                  key={r.id}
                  type="button"
                  onClick={() => void handleSelectRun(r.id)}
                  className="grid w-full grid-cols-[90px_140px_100px_1fr_160px] items-center px-4 py-2.5 text-left text-xs transition hover:bg-[#faf9fc]"
                >
                  <div className="font-mono font-semibold text-[#1d4ed8]">#{r.id}</div>
                  <div className="truncate text-[#2b223d]">{r.patrol_name}</div>
                  <div>
                    <PriorityPill severity={r.overall_severity} />
                  </div>
                  <div className="truncate pr-4 text-[#4b4259]">{r.executive_summary}</div>
                  <div className="text-right text-[#6e6580]">{formatTime(r.created_at, locale)}</div>
                </button>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* === 视图 4: Dashboards === */}
      {railSection === "dashboards" && activeProject && (
        <div className="p-4">
          <div className="mb-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-md border border-[#e2dfec] bg-white p-4">
              <div className="text-[11px] font-semibold uppercase text-[#6e6580]">
                {t("dash.overallStatus")}
              </div>
              <div className="mt-2 text-xl font-bold uppercase text-[#1d1729]">
                {report?.overall_severity ?? "-"}
              </div>
              <div className="mt-1 text-xs text-[#8b829c]">{relativeTime(activeRun?.created_at)}</div>
            </div>
            <div className="rounded-md border border-[#e2dfec] bg-white p-4">
              <div className="text-[11px] font-semibold uppercase text-[#6e6580]">
                {t("dash.monitoredServices")}
              </div>
              <div className="mt-2 text-xl font-bold text-[#1d1729]">
                {activeProject.services_count ?? 0}
              </div>
              <div className="mt-1 text-xs text-[#8b829c]">
                {t("dash.checksCollected", { n: observations.length })}
              </div>
            </div>
            <div className="rounded-md border border-[#e2dfec] bg-white p-4">
              <div className="text-[11px] font-semibold uppercase text-[#6e6580]">
                {t("dash.activeFindings")}
              </div>
              <div className="mt-2 text-xl font-bold text-[#1d1729]">{findings.length}</div>
              <div className="mt-1 text-xs text-[#8b829c]">
                {t("aiModal.analyzer")}: {analyzerMeta.name}
              </div>
            </div>
            <div className="rounded-md border border-[#e2dfec] bg-white p-4">
              <div className="text-[11px] font-semibold uppercase text-[#6e6580]">
                {t("dash.patrolRuns")}
              </div>
              <div className="mt-2 text-xl font-bold text-[#1d1729]">{runs.length}</div>
              <div className="mt-1 text-xs text-[#8b829c]">
                {t("dash.nextRun", { time: formatTime(activeProject.next_run_at, locale) })}
              </div>
            </div>
          </div>

          <div className="rounded-md border border-[#e2dfec] bg-[#faf9fc] p-4 text-xs text-[#3e3446]">
            <div className="mb-1 flex items-center gap-1.5 font-semibold text-[#1d1729]">
              <Sparkles className="h-3.5 w-3.5 text-[#2563eb]" />
              {t("dash.aiSummaryTitle")}
            </div>
            <p>{report?.executive_summary || t("dash.noSummary")}</p>
          </div>
        </div>
      )}

      {/* === 新建项目弹窗 === */}
      {showCreateModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-[#1d1729]/30 p-4"
          onClick={() => setShowCreateModal(false)}
        >
          <form
            onSubmit={handleCreateProject}
            onClick={(e) => e.stopPropagation()}
            className="max-h-[90vh] w-full max-w-lg space-y-4 overflow-y-auto rounded-xl border border-[#e2dfec] bg-white p-5 shadow-xl"
          >
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-bold text-[#1d1729]">
                {isZh ? "新建 AI 值守项目" : "New Autonomous AI Project"}
              </h2>
              <button
                type="button"
                onClick={() => setShowCreateModal(false)}
                className="rounded p-1 text-[#6e6580] hover:bg-[#f4f2f8]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-[#3e3446]">
                {isZh ? "项目名称" : "Project Name"}
              </label>
              <input
                type="text"
                required
                autoFocus
                value={newProjName}
                onChange={(e) => setNewProjName(e.target.value)}
                placeholder={isZh ? "例如：核心交易链路运维巡查" : "e.g. Core API Ops Patrol"}
                className="w-full rounded-md border border-[#d9d5e3] px-3 py-2 text-xs text-[#1d1729] outline-none focus:border-[#2563eb]"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-[#3e3446]">
                {isZh ? "初步目标（可进入项目后再补充）" : "Initial Goal (optional)"}
              </label>
              <textarea
                rows={3}
                value={newProjGoal}
                onChange={(e) => setNewProjGoal(e.target.value)}
                placeholder={
                  isZh
                    ? "例如：全天候监控内部 API 可用性、延迟和 TLS 证书有效期，异常时发飞书告警。"
                    : "e.g. Monitor internal API health, latency, and TLS certs 24/7 with Feishu alerts."
                }
                className="w-full rounded-md border border-[#d9d5e3] px-3 py-2 text-xs text-[#1d1729] outline-none focus:border-[#2563eb]"
              />
            </div>

            <EngineSelector
              engines={engines}
              value={newProjEngine}
              onChange={setNewProjEngine}
              isZh={isZh}
            />

            <KnowledgeMountPicker
              value={newProjMounts}
              onChange={setNewProjMounts}
              compact
              title={isZh ? "挂载知识（可选）" : "Mount knowledge (optional)"}
            />

            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setShowCreateModal(false)}
                className="rounded-md border border-[#d9d5e3] bg-white px-3 py-1.5 text-xs font-medium text-[#3e3446] hover:bg-[#faf9fc]"
              >
                {t("common.cancel")}
              </button>
              <button
                type="submit"
                disabled={creatingProject}
                className="rounded-md bg-[#2563eb] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1d4ed8] disabled:opacity-60"
              >
                {creatingProject
                  ? isZh
                    ? "创建中..."
                    : "Creating..."
                  : isZh
                    ? "创建并进入项目"
                    : "Create & Enter"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* === Issue 详情抽屉 === */}
      {selectedFinding && (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-[#1d1729]/25"
          onClick={() => setSelectedFinding(null)}
        >
          <div
            className="flex h-full w-full max-w-lg flex-col border-l border-[#e2dfec] bg-white shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-[#e6e4ec] px-5 py-3.5">
              <div className="min-w-0">
                <div className="truncate text-sm font-bold text-[#1d1729]">
                  {selectedFinding.service}::{selectedFinding.title}
                </div>
                <div className="mt-0.5 text-xs text-[#6e6580]">
                  {t("drawer.category")}: {selectedFinding.category} · {t("drawer.severity")}:{" "}
                  {selectedFinding.severity.toUpperCase()}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setSelectedFinding(null)}
                className="rounded p-1 text-[#6e6580] hover:bg-[#f4f2f8] hover:text-[#1d1729]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex-1 space-y-4 overflow-y-auto p-5 text-xs">
              <div>
                <div className="mb-1 text-[11px] font-semibold uppercase text-[#6e6580]">
                  {t("drawer.description")}
                </div>
                <p className="rounded-md border border-[#e6e4ec] bg-[#faf9fc] p-3 text-[#2b223d]">
                  {selectedFinding.description}
                </p>
              </div>
              <div>
                <div className="mb-1 flex items-center gap-1.5 text-[11px] font-semibold uppercase text-[#1d4ed8]">
                  <Sparkles className="h-3.5 w-3.5" />
                  {t("drawer.recommendation")}
                </div>
                <p className="rounded-md border border-[#bfdbfe] bg-[#eff6ff] p-3 text-[#2b223d]">
                  {selectedFinding.recommendation}
                </p>
              </div>
              {selectedFinding.evidence.length > 0 && (
                <div>
                  <div className="mb-1 text-[11px] font-semibold uppercase text-[#6e6580]">
                    {t("drawer.evidence")}
                  </div>
                  <ul className="space-y-1.5 rounded-md border border-[#e6e4ec] bg-[#faf9fc] p-3 font-mono text-[11px] text-[#3e3446]">
                    {selectedFinding.evidence.map((ev, i) => (
                      <li key={i} className="break-all">
                        • {ev}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* === Ask AI 摘要弹窗 === */}
      {showAiModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-[#1d1729]/30 p-4"
          onClick={() => setShowAiModal(false)}
        >
          <div
            className="w-full max-w-md rounded-xl border border-[#e2dfec] bg-white p-5 shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-bold text-[#1d1729]">
                <Sparkles className="h-4 w-4 text-[#2563eb]" />
                {t("aiModal.title")}
              </div>
              <button
                type="button"
                onClick={() => setShowAiModal(false)}
                className="rounded p-1 text-[#6e6580] hover:bg-[#f4f2f8]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <p className="rounded-lg border border-[#bfdbfe] bg-[#eff6ff] p-3.5 text-xs leading-relaxed text-[#2b223d]">
              {report?.executive_summary || activeProject?.plan?.summary || t("aiModal.empty")}
            </p>
            <div className="mt-3 space-y-1.5 text-[11.5px] text-[#6e6580]">
              <div>
                {t("aiModal.analyzer")}: {analyzerMeta.name}
                {analyzerMeta.mock ? " (Mock)" : ""}
              </div>
              {activeProject?.plan && (
                <div>
                  {t("aiModal.interval")}: {activeProject.plan.interval_minutes}m
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* === 账户信息弹窗 === */}
      {showAccountModal && user && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-[#1d1729]/30 p-4"
          onClick={() => setShowAccountModal(false)}
        >
          <div
            className="w-full max-w-sm rounded-xl border border-[#e2dfec] bg-white p-5 shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-sm font-bold text-[#1d1729]">{t("accountModal.title")}</h2>
              <button
                type="button"
                onClick={() => setShowAccountModal(false)}
                className="rounded p-1 text-[#6e6580] hover:bg-[#f4f2f8]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="space-y-2.5 text-xs">
              <div className="flex items-center justify-between rounded-md border border-[#e6e4ec] bg-[#faf9fc] px-3 py-2">
                <span className="text-[#6e6580]">{t("accountModal.username")}</span>
                <span className="font-semibold text-[#1d1729]">{user.username}</span>
              </div>
              <div className="flex items-center justify-between rounded-md border border-[#e6e4ec] bg-[#faf9fc] px-3 py-2">
                <span className="text-[#6e6580]">{isZh ? "角色" : "Role"}</span>
                <span className="rounded bg-[#eff6ff] px-2 py-0.5 font-mono text-[11px] font-semibold uppercase text-[#1e40af]">
                  {user.role || "member"}
                </span>
              </div>
              <div className="flex items-center justify-between rounded-md border border-[#e6e4ec] bg-[#faf9fc] px-3 py-2">
                <span className="text-[#6e6580]">{t("accountModal.2fa")}</span>
                <span
                  className={`inline-flex items-center gap-1 font-semibold ${
                    user.totp_enabled ? "text-emerald-700" : "text-amber-700"
                  }`}
                >
                  <ShieldCheck className="h-3.5 w-3.5" />
                  {user.totp_enabled ? t("menu.2faOn") : t("menu.2faOff")}
                </span>
              </div>
            </div>
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => {
                  setShowAccountModal(false);
                  setShowSettingsModal(true);
                }}
                className="rounded-md border border-[#d9d5e3] bg-white px-3 py-1.5 text-xs font-medium text-[#2b223d] hover:bg-[#faf9fc]"
              >
                {t("accountModal.goSettings")}
              </button>
              <button
                type="button"
                onClick={() => setShowAccountModal(false)}
                className="rounded-md bg-[#2563eb] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#1d4ed8]"
              >
                {t("common.close")}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* === 安全与 2FA 设置弹窗 === */}
      {showSettingsModal && user && (
        <SecurityModal
          username={user.username}
          totpEnabled={user.totp_enabled}
          onClose={() => setShowSettingsModal(false)}
          onUpdated={(enabled) => setUser((prev) => (prev ? { ...prev, totp_enabled: enabled } : prev))}
        />
      )}
    </SentryShell>
  );
}
