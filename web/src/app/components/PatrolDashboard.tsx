"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock,
  History,
  LogOut,
  Play,
  RefreshCw,
  Server,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { SecurityModal } from "./SecurityModal";
import type {
  CheckCategory,
  Observation,
  RunDetail,
  RunSummary,
  ScoutStatus,
  Severity,
} from "@/types/patrol";

const SEVERITY_RANK: Record<Severity, number> = {
  ok: 0,
  info: 1,
  warning: 2,
  critical: 3,
};

const SEVERITY_STYLES: Record<Severity, string> = {
  ok: "bg-emerald-50 text-emerald-700 border-emerald-200",
  info: "bg-sky-50 text-sky-700 border-sky-200",
  warning: "bg-amber-50 text-amber-700 border-amber-200",
  critical: "bg-rose-50 text-rose-700 border-rose-200",
};

const FINDING_BORDER: Record<Severity, string> = {
  ok: "border-l-emerald-500",
  info: "border-l-sky-500",
  warning: "border-l-amber-500",
  critical: "border-l-rose-500",
};

function formatTime(iso?: string | null): string {
  if (!iso) return "-";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("zh-CN", { hour12: false });
}

function SeverityBadge({ severity }: { severity: Severity }) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-bold uppercase tracking-wider ${SEVERITY_STYLES[severity]}`}
    >
      {severity}
    </span>
  );
}

export function PatrolDashboard() {
  const router = useRouter();
  const [user, setUser] = useState<{ username: string; totp_enabled: boolean } | null>(null);
  const [showSecurityModal, setShowSecurityModal] = useState(false);
  const [status, setStatus] = useState<ScoutStatus | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [activeRun, setActiveRun] = useState<RunDetail | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<number | null>(null);
  const [categoryFilter, setCategoryFilter] = useState<"all" | CheckCategory>("all");
  const [dryRunToggle, setDryRunToggle] = useState(false);
  const [triggering, setTriggering] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadAll = useCallback(
    async (keepRunId: number | null = selectedRunId) => {
      try {
        setErrorMsg(null);
        const [meRes, stRes, runsRes, latestRes] = await Promise.all([
          fetch("/api/auth/me", { cache: "no-store" }),
          fetch("/api/status", { cache: "no-store" }),
          fetch("/api/runs?limit=20", { cache: "no-store" }),
          keepRunId === null ? fetch("/api/runs/latest", { cache: "no-store" }) : Promise.resolve(null),
        ]);

        if (meRes.status === 401 || stRes.status === 401 || runsRes.status === 401) {
          router.replace("/login");
          return;
        }

        if (!stRes.ok || !runsRes.ok) {
          throw new Error(`后端响应异常 (HTTP ${stRes.status}/${runsRes.status})`);
        }

        if (meRes.ok) {
          const meData = await meRes.json();
          setUser(meData.user ?? null);
        }

        const stData: ScoutStatus = await stRes.json();
        const runsData: { runs: RunSummary[] } = await runsRes.json();
        setStatus(stData);
        setRuns(runsData.runs || []);

        if (latestRes && latestRes.ok) {
          const latestData: { run: RunDetail | null } = await latestRes.json();
          setActiveRun(latestData.run);
        }

        if (stData.last_error) {
          setErrorMsg(`最近一次运行告警: ${stData.last_error}`);
        }
      } catch (err) {
        setErrorMsg(`无法连接巡查后端: ${err instanceof Error ? err.message : String(err)}`);
      }
    },
    [router, selectedRunId],
  );

  const handleLogout = async () => {
    await fetch("/api/auth/logout", { method: "POST" }).catch(() => {});
    router.replace("/login");
    router.refresh();
  };

  useEffect(() => {
    void loadAll();
    const timer = setInterval(() => {
      void loadAll();
    }, 15000);
    return () => clearInterval(timer);
  }, [loadAll]);

  const handleSelectRun = async (runId: number) => {
    try {
      setErrorMsg(null);
      const res = await fetch(`/api/runs/${runId}`, { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data: { run: RunDetail } = await res.json();
      setSelectedRunId(runId);
      setActiveRun(data.run);
    } catch (err) {
      setErrorMsg(`加载历史记录 #${runId} 失败: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleBackLatest = async () => {
    setSelectedRunId(null);
    await loadAll(null);
  };

  const handleTriggerPatrol = async () => {
    setTriggering(true);
    setErrorMsg(null);
    try {
      const res = await fetch("/api/patrol/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ dry_run: dryRunToggle }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `HTTP ${res.status}`);
      }
      setSelectedRunId(null);
      await loadAll(null);
    } catch (err) {
      setErrorMsg(`触发巡查失败: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setTriggering(false);
    }
  };

  const report = activeRun?.report ?? null;
  const observations = activeRun?.observations ?? [];
  const findings = report?.findings ?? [];

  const serviceGroups = useMemo(() => {
    const metaMap = new Map((status?.services ?? []).map((s) => [s.name, s]));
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
      const meta = metaMap.get(name);
      return {
        name,
        owner: items[0]?.owner || meta?.owner || "unassigned",
        baseUrl: meta?.base_url || "",
        worst,
        items,
      };
    });
  }, [observations, status?.services]);

  const filteredFindings = useMemo(() => {
    if (categoryFilter === "all") return findings;
    return findings.filter((f) => f.category === categoryFilter);
  }, [findings, categoryFilter]);

  const severityCounts = useMemo(() => {
    return {
      critical: findings.filter((f) => f.severity === "critical").length,
      warning: findings.filter((f) => f.severity === "warning").length,
      info: findings.filter((f) => f.severity === "info").length,
    };
  }, [findings]);

  const isBusy = Boolean(status?.is_running || triggering);

  return (
    <main className="mx-auto max-w-[1320px] bg-white px-5 py-6 pb-14 text-slate-900">
      {/* Top Bar */}
      <header className="mb-5 flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white px-5 py-4 shadow-sm">
        <div className="flex items-center gap-3.5">
          <div className="grid h-10 w-10 place-items-center rounded-xl bg-slate-900 text-base font-extrabold text-white">
            IS
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-lg font-bold tracking-tight text-slate-900">
                inno-scout · AI 服务巡查台
              </h1>
              <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                Next.js
              </span>
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500">
              <span className="inline-flex items-center gap-1.5 text-slate-700">
                <span
                  className={`h-2 w-2 rounded-full ${
                    isBusy ? "animate-pulse bg-sky-500" : "bg-emerald-500"
                  }`}
                />
                {isBusy ? "正在巡查中..." : "常驻运行中"}
              </span>
              <span>
                Analyzer: {status?.analyzer_name ?? "-"}
                {status?.mock_ai ? " (Mock)" : ""}
              </span>
              <span>周期: {status ? `${status.interval_minutes}m` : "-"}</span>
              <span>
                通知通道: {status?.notifiers.length ? status.notifiers.join(", ") : "未配置"}
              </span>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <label className="flex cursor-pointer select-none items-center gap-2 text-xs text-slate-600">
            <input
              type="checkbox"
              checked={dryRunToggle}
              onChange={(e) => setDryRunToggle(e.target.checked)}
              className="h-3.5 w-3.5 rounded border-slate-300 text-slate-900"
            />
            仅试跑 (Dry-run)
          </label>
          <button
            type="button"
            onClick={() => void loadAll()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            刷新
          </button>
          <button
            type="button"
            disabled={isBusy}
            onClick={() => void handleTriggerPatrol()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
          >
            <Play className="h-3.5 w-3.5" />
            {isBusy ? "巡查中..." : "立即巡查"}
          </button>
          <button
            type="button"
            onClick={() => setShowSecurityModal(true)}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-medium transition ${
              user?.totp_enabled
                ? "border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-100"
                : "border-amber-200 bg-amber-50 text-amber-800 hover:bg-amber-100"
            }`}
            title="管理 TOTP 2FA 两步验证"
          >
            <ShieldCheck className="h-3.5 w-3.5" />
            {user?.totp_enabled ? "2FA 已开启" : "绑定 2FA"}
          </button>
          <button
            type="button"
            onClick={() => void handleLogout()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-600 transition hover:bg-slate-50 hover:text-slate-900"
            title="退出登录"
          >
            <LogOut className="h-3.5 w-3.5" />
            退出
          </button>
        </div>
      </header>

      {showSecurityModal && user && (
        <SecurityModal
          username={user.username}
          totpEnabled={user.totp_enabled}
          onClose={() => setShowSecurityModal(false)}
          onUpdated={(enabled) => setUser((prev) => (prev ? { ...prev, totp_enabled: enabled } : prev))}
        />
      )}

      {errorMsg && (
        <div className="mb-4 flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* KPI Row */}
      <section className="mb-5 grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="mb-2 flex items-center justify-between text-xs uppercase tracking-wider text-slate-500">
            <span>当前综合等级</span>
            <Activity className="h-4 w-4 text-slate-400" />
          </div>
          <div className="flex items-center gap-2 text-2xl font-bold">
            {report ? <SeverityBadge severity={report.overall_severity} /> : <span className="text-slate-400">-</span>}
          </div>
          <div className="mt-2 text-xs text-slate-500">
            {activeRun
              ? `${selectedRunId !== null ? `历史 #${activeRun.id} · ` : ""}${formatTime(activeRun.created_at)}`
              : "等待首次巡查完成"}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="mb-2 flex items-center justify-between text-xs uppercase tracking-wider text-slate-500">
            <span>监控服务数</span>
            <Server className="h-4 w-4 text-slate-400" />
          </div>
          <div className="text-2xl font-bold text-slate-900">{status?.services_count ?? 0}</div>
          <div className="mt-2 text-xs text-slate-500">本次观测指标 {observations.length} 项</div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="mb-2 flex items-center justify-between text-xs uppercase tracking-wider text-slate-500">
            <span>异常发现 (Findings)</span>
            <ShieldAlert className="h-4 w-4 text-slate-400" />
          </div>
          <div className="text-2xl font-bold text-slate-900">{findings.length}</div>
          <div className="mt-2 text-xs text-slate-500">
            Critical {severityCounts.critical} · Warning {severityCounts.warning} · Info{" "}
            {severityCounts.info}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="mb-2 flex items-center justify-between text-xs uppercase tracking-wider text-slate-500">
            <span>历史巡查记录</span>
            <Clock className="h-4 w-4 text-slate-400" />
          </div>
          <div className="text-2xl font-bold text-slate-900">{runs.length}</div>
          <div className="mt-2 text-xs text-slate-500">
            下次巡查: {formatTime(status?.next_run_at)}
          </div>
        </div>
      </section>

      {/* AI Executive Summary */}
      <section className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50/70 px-5 py-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2 text-sm font-medium text-slate-900">
            <Sparkles className="h-4 w-4 text-indigo-600" />
            <span>{report?.executive_summary || "暂无巡查报告，点击右上角「立即巡查」开始。"}</span>
          </div>
          {report && (
            <div className="text-xs text-slate-500">
              任务: {report.patrol_name} · 分析器: {report.analyzer_name} · 生成时间:{" "}
              {formatTime(report.generated_at)}
            </div>
          )}
        </div>
        {selectedRunId !== null && (
          <button
            type="button"
            onClick={() => void handleBackLatest()}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            回到最新报告
          </button>
        )}
      </section>

      {/* Main Content */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="space-y-5 lg:col-span-8">
          {/* Service Matrix */}
          <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-sm font-bold text-slate-900">服务健康与安全矩阵</h2>
              <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-xs text-slate-600">
                {serviceGroups.length} 服务
              </span>
            </div>

            {serviceGroups.length === 0 ? (
              <div className="rounded-lg border border-dashed border-slate-200 py-8 text-center text-xs text-slate-500">
                暂无服务观测数据
              </div>
            ) : (
              <div className="space-y-3">
                {serviceGroups.map((svc) => (
                  <div
                    key={svc.name}
                    className="rounded-xl border border-slate-200 bg-white p-4"
                  >
                    <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="text-sm font-bold text-slate-900">{svc.name}</span>
                          <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] text-slate-600">
                            {svc.owner}
                          </span>
                        </div>
                        {svc.baseUrl && (
                          <div className="mt-0.5 font-mono text-xs text-slate-500">
                            {svc.baseUrl}
                          </div>
                        )}
                      </div>
                      <SeverityBadge severity={svc.worst} />
                    </div>

                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                      {svc.items.map((obs, idx) => (
                        <div
                          key={`${obs.check_name}-${idx}`}
                          className="rounded-lg border border-slate-200 bg-slate-50/50 p-3"
                        >
                          <div className="mb-1 flex items-center justify-between gap-2 text-xs font-semibold text-slate-800">
                            <span className="truncate">{obs.check_name}</span>
                            <SeverityBadge severity={obs.passed ? "ok" : obs.severity_hint} />
                          </div>
                          <p className="break-words text-xs text-slate-600">{obs.summary}</p>
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* AI Findings */}
          <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-bold text-slate-900">AI 研判发现与修复建议</h2>
              <div className="inline-flex gap-1.5">
                {(
                  [
                    ["all", "全部"],
                    ["health", "健康"],
                    ["security", "安全"],
                  ] as const
                ).map(([val, label]) => (
                  <button
                    key={val}
                    type="button"
                    onClick={() => setCategoryFilter(val)}
                    className={`rounded-md border px-2.5 py-1 text-xs transition ${
                      categoryFilter === val
                        ? "border-slate-900 bg-slate-900 text-white"
                        : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>

            {filteredFindings.length === 0 ? (
              <div className="flex items-center justify-center gap-2 rounded-lg border border-dashed border-slate-200 py-8 text-xs text-slate-500">
                <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                当前筛选条件下无异常发现
              </div>
            ) : (
              <div className="space-y-3">
                {filteredFindings.map((f, idx) => (
                  <div
                    key={`${f.service}-${f.title}-${idx}`}
                    className={`rounded-xl border border-slate-200 border-l-4 bg-white p-4 ${FINDING_BORDER[f.severity]}`}
                  >
                    <div className="mb-1.5 flex flex-wrap items-center gap-2">
                      <SeverityBadge severity={f.severity} />
                      <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] uppercase text-slate-600">
                        {f.category}
                      </span>
                      <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] text-slate-700">
                        {f.service}
                      </span>
                      <span className="text-sm font-semibold text-slate-900">{f.title}</span>
                    </div>
                    <p className="mb-2.5 text-xs text-slate-600">{f.description}</p>
                    <div className="rounded-lg border border-sky-200 bg-sky-50/70 px-3 py-2 text-xs text-sky-900">
                      <span className="font-semibold">AI 建议：</span>
                      {f.recommendation}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>

        {/* History Sidebar */}
        <aside className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm lg:col-span-4">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="inline-flex items-center gap-1.5 text-sm font-bold text-slate-900">
              <History className="h-4 w-4 text-slate-500" />
              历史巡查记录
            </h2>
            <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-xs text-slate-500">
              最近 20 次
            </span>
          </div>

          {runs.length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-200 py-8 text-center text-xs text-slate-500">
              暂无历史记录
            </div>
          ) : (
            <div className="max-h-[600px] space-y-2 overflow-y-auto pr-1">
              {runs.map((r) => {
                const isActive = activeRun?.id === r.id;
                return (
                  <button
                    key={r.id}
                    type="button"
                    onClick={() => void handleSelectRun(r.id)}
                    className={`w-full rounded-lg border p-3 text-left transition ${
                      isActive
                        ? "border-slate-900 bg-slate-50"
                        : "border-slate-200 bg-white hover:bg-slate-50"
                    }`}
                  >
                    <div className="mb-1 flex items-center justify-between gap-2 text-xs">
                      <span className="font-medium text-slate-700">
                        #{r.id} · {formatTime(r.created_at)}
                      </span>
                      <SeverityBadge severity={r.overall_severity} />
                    </div>
                    <p className="line-clamp-2 text-xs text-slate-500">{r.executive_summary}</p>
                  </button>
                );
              })}
            </div>
          )}
        </aside>
      </div>
    </main>
  );
}
