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
  Download,
  FileText,
  History,
  KeyRound,
  Loader2,
  MessageSquare,
  Paperclip,
  Play,
  Puzzle,
  Radio,
  RotateCw,
  Save,
  Send,
  Sparkles,
  Terminal,
  Webhook,
  X,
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
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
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
  ProjectSessionRecord,
  RunnerRecord,
  RuntimeEngine,
  SessionFileInfo,
  SessionMessage,
} from "@/types/patrol";

const SESSION_ACTIVE_STATUSES = new Set(["queued", "running", "pending", "in_progress"]);
const SESSION_FAILED_STATUSES = new Set(["failed", "error", "cancelled", "timeout"]);

function isSessionActive(status?: string): boolean {
  return SESSION_ACTIVE_STATUSES.has((status || "").toLowerCase());
}

function isSessionFailed(status?: string): boolean {
  return SESSION_FAILED_STATUSES.has((status || "").toLowerCase());
}

function statusBadgeVariant(
  status?: string,
): "success" | "destructive" | "warning" | "outline" {
  const s = (status || "").toLowerCase();
  if (s === "completed" || s === "succeeded" || s === "ok" || s === "success") return "success";
  if (isSessionFailed(s)) return "destructive";
  if (isSessionActive(s)) return "warning";
  return "outline";
}

function formatBytes(size?: number | null): string {
  if (size === undefined || size === null || Number.isNaN(Number(size))) return "";
  const n = Number(size);
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

function formatSessionTime(value?: string | null): string {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  const pad = (x: number) => String(x).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function sessionOutputText(session: ProjectSessionRecord | null): string {
  if (!session) return "";
  if (session.output) return session.output;
  if (session.text) return session.text;
  const msgs = session.messages || [];
  for (let i = msgs.length - 1; i >= 0; i -= 1) {
    if (msgs[i].role === "assistant" && msgs[i].content) return msgs[i].content;
  }
  return "";
}

/** 将 invoke / poll / messages 响应归一化为 ProjectSessionRecord */
function normalizeSessionPayload(
  data: Record<string, unknown>,
  fallback?: Partial<ProjectSessionRecord>,
): ProjectSessionRecord {
  const nested = data.session as Record<string, unknown> | undefined;
  const src: Record<string, unknown> =
    nested && typeof nested === "object" ? { ...data, ...nested } : data;
  const artifacts = Array.isArray(src.artifacts) ? (src.artifacts as SessionFileInfo[]) : undefined;
  const inputFiles = Array.isArray(src.input_files)
    ? (src.input_files as SessionFileInfo[])
    : Array.isArray(src.files)
      ? (src.files as SessionFileInfo[])
      : undefined;
  return {
    ...(fallback || {}),
    ...(src as Partial<ProjectSessionRecord>),
    session_id: String(src.session_id ?? fallback?.session_id ?? ""),
    status: String(src.status ?? fallback?.status ?? "completed"),
    output: (src.output as string | undefined) ?? (src.text as string | undefined) ?? fallback?.output,
    text: (src.text as string | undefined) ?? (src.output as string | undefined) ?? fallback?.text,
    summary: (src.summary as string | undefined) ?? fallback?.summary,
    artifacts: artifacts ?? fallback?.artifacts ?? [],
    input_files: inputFiles ?? fallback?.input_files ?? [],
    engine_used:
      (nested?.engine_used as string | undefined) ??
      (src.engine_used as string | undefined) ??
      fallback?.engine_used,
    duration_ms:
      (nested?.duration_ms as number | undefined) ??
      (typeof src.duration_ms === "number" ? (src.duration_ms as number) : fallback?.duration_ms),
  };
}

function artifactDownloadUrl(
  projectId: number,
  sessionId: string,
  artifact: SessionFileInfo,
): string {
  if (artifact.download_url) return artifact.download_url;
  return `/api/projects/${projectId}/sessions/${encodeURIComponent(sessionId)}/artifacts/${encodeURIComponent(artifact.filename)}`;
}

const sleep = (ms: number) => new Promise<void>((resolve) => window.setTimeout(resolve, ms));

/** 多文件选择器：隐藏 input + 选择按钮 + 可删除的附件 chip */
function FileAttachmentPicker({
  id,
  files,
  onChange,
  isZh,
  disabled,
  compact,
}: {
  id: string;
  files: File[];
  onChange: (files: File[]) => void;
  isZh: boolean;
  disabled?: boolean;
  compact?: boolean;
}) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  return (
    <div className={cn("space-y-1.5", compact && "space-y-1")}>
      <input
        ref={inputRef}
        id={id}
        type="file"
        multiple
        className="hidden"
        disabled={disabled}
        onChange={(e) => {
          const picked = Array.from(e.target.files || []);
          if (picked.length > 0) {
            const existingKeys = new Set(files.map((f) => `${f.name}:${f.size}:${f.lastModified}`));
            const merged = [
              ...files,
              ...picked.filter((f) => !existingKeys.has(`${f.name}:${f.size}:${f.lastModified}`)),
            ];
            onChange(merged);
          }
          // 允许重复选择同一个文件
          e.target.value = "";
        }}
      />
      <div className="flex flex-wrap items-center gap-1.5">
        <Button
          type="button"
          variant="outline"
          size="sm"
          className={cn("h-7 px-2 text-[11px]", compact && "h-6 px-2")}
          disabled={disabled}
          onClick={() => inputRef.current?.click()}
        >
          <Paperclip className="h-3 w-3" />
          {isZh ? "添加附件" : "Add files"}
        </Button>
        {files.length > 0 && (
          <span className="text-[11px] text-muted-foreground">
            {isZh ? `已选 ${files.length} 个文件` : `${files.length} file(s) selected`}
          </span>
        )}
      </div>
      {files.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {files.map((f, idx) => (
            <span
              key={`${f.name}-${f.size}-${f.lastModified}-${idx}`}
              className="inline-flex max-w-[220px] items-center gap-1 rounded-full border border-border bg-white px-2 py-0.5 text-[11px] text-slate-700"
              title={`${f.name}${f.size ? ` · ${formatBytes(f.size)}` : ""}`}
            >
              <FileText className="h-3 w-3 shrink-0 text-slate-400" />
              <span className="min-w-0 flex-1 truncate">{f.name}</span>
              {f.size > 0 && (
                <span className="shrink-0 text-[10px] text-muted-foreground">
                  {formatBytes(f.size)}
                </span>
              )}
              <button
                type="button"
                aria-label={isZh ? "移除附件" : "Remove file"}
                className="shrink-0 rounded-full p-0.5 text-slate-400 hover:bg-slate-100 hover:text-rose-600"
                disabled={disabled}
                onClick={() => onChange(files.filter((_, i) => i !== idx))}
              >
                <X className="h-3 w-3" />
              </button>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

/** 会话结果卡片：session 元信息 + Agent 文字输出 + 产物附件下载 + 同会话继续追问 */
function SessionViewerCard({
  projectId,
  session,
  isZh,
  onSessionChange,
  onRefreshList,
}: {
  projectId: number;
  session: ProjectSessionRecord;
  isZh: boolean;
  onSessionChange: (session: ProjectSessionRecord) => void;
  onRefreshList: () => void;
}) {
  const [followUpInput, setFollowUpInput] = useState("");
  const [followUpFiles, setFollowUpFiles] = useState<File[]>([]);
  const [sendingFollowUp, setSendingFollowUp] = useState(false);
  const [followUpError, setFollowUpError] = useState<string | null>(null);

  const sessionId = session.session_id;
  const status = (session.status || "").toLowerCase();
  const active = isSessionActive(status);
  const failed = isSessionFailed(status);
  const outputText = sessionOutputText(session);
  const artifacts = session.artifacts || [];
  const messages: SessionMessage[] = Array.isArray(session.messages) ? session.messages : [];

  const handleSendFollowUp = async () => {
    const text = followUpInput.trim();
    if ((!text && followUpFiles.length === 0) || sendingFollowUp || !sessionId) return;
    setSendingFollowUp(true);
    setFollowUpError(null);
    try {
      const form = new FormData();
      form.append("input", text);
      for (const f of followUpFiles) form.append("files", f, f.name);
      const res = await fetch(
        `/api/projects/${projectId}/sessions/${encodeURIComponent(sessionId)}/messages`,
        { method: "POST", body: form },
      );
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      const next = normalizeSessionPayload(data as Record<string, unknown>, session);
      onSessionChange(next);
      setFollowUpInput("");
      setFollowUpFiles([]);
      onRefreshList();
    } catch (err) {
      setFollowUpError(err instanceof Error ? err.message : String(err));
    } finally {
      setSendingFollowUp(false);
    }
  };

  return (
    <div className="space-y-3 rounded-md border border-emerald-200 bg-white p-3 text-xs shadow-sm">
      {/* Session header */}
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge variant={statusBadgeVariant(status)} className="text-[10.5px] uppercase">
          {active && <Loader2 className="mr-1 h-3 w-3 animate-spin" />}
          {status || "completed"}
        </Badge>
        <button
          type="button"
          title={isZh ? "复制 session_id" : "Copy session_id"}
          onClick={() => {
            if (sessionId) void navigator.clipboard?.writeText(sessionId).catch(() => undefined);
          }}
          className="inline-flex max-w-[240px] items-center gap-1 rounded border border-border bg-slate-50 px-1.5 py-0.5 font-mono text-[10.5px] text-slate-600 hover:bg-slate-100"
        >
          <span className="truncate">{sessionId || "-"}</span>
          <Copy className="h-2.5 w-2.5 shrink-0" />
        </button>
        {session.engine_used && (
          <Badge variant="outline" className="font-mono text-[10px]">
            {session.engine_used}
          </Badge>
        )}
        {typeof session.duration_ms === "number" && (
          <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
            <Clock className="h-3 w-3" />
            {session.duration_ms} ms
          </span>
        )}
        {session.created_at && (
          <span className="text-[11px] text-muted-foreground">
            {formatSessionTime(session.created_at)}
          </span>
        )}
      </div>

      {active && (
        <div className="flex items-center gap-1.5 rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11.5px] text-amber-700">
          <Loader2 className="h-3.5 w-3.5 animate-spin" />
          {isZh
            ? "Agent 正在异步执行，页面每 1.5 秒自动刷新会话状态..."
            : "Agent is running asynchronously — polling session status every 1.5s..."}
        </div>
      )}

      {failed && (
        <div className="rounded-md border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-[11.5px] text-rose-700">
          {session.error || (isZh ? "会话执行失败" : "Session failed")}
        </div>
      )}

      {session.summary && (
        <div>
          <div className="mb-1 text-[11px] font-semibold text-slate-700">
            {isZh ? "摘要" : "Summary"}
          </div>
          <p className="leading-relaxed text-slate-600">{session.summary}</p>
        </div>
      )}

      {/* Agent 文字输出 */}
      <div>
        <div className="mb-1 flex items-center gap-1.5 text-[11px] font-semibold text-slate-700">
          <MessageSquare className="h-3 w-3 text-emerald-600" />
          {isZh ? "Agent 文字输出" : "Agent Text Output"}
        </div>
        {outputText ? (
          <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-words rounded-md border border-border bg-slate-50 px-3 py-2.5 font-mono text-[11.5px] leading-relaxed text-slate-700">
            {outputText}
          </pre>
        ) : (
          <p className="rounded-md border border-dashed border-border px-3 py-2 text-[11px] text-muted-foreground">
            {active
              ? isZh
                ? "等待 Agent 输出..."
                : "Waiting for agent output..."
              : isZh
                ? "本次会话没有文字输出。"
                : "No text output in this session."}
          </p>
        )}
      </div>

      {/* 输入附件（只读展示） */}
      {(session.input_files?.length || 0) > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] font-semibold text-slate-700">
            {isZh ? "输入附件" : "Input files"}:
          </span>
          {session.input_files!.map((f, idx) => (
            <span
              key={`${f.filename}-${idx}`}
              className="inline-flex max-w-[200px] items-center gap-1 rounded-full border border-border bg-slate-50 px-2 py-0.5 text-[10.5px] text-slate-600"
              title={f.filename}
            >
              <Paperclip className="h-2.5 w-2.5 shrink-0" />
              <span className="truncate">{f.filename}</span>
              {f.size ? (
                <span className="shrink-0 text-muted-foreground">{formatBytes(f.size)}</span>
              ) : null}
            </span>
          ))}
        </div>
      )}

      {/* 产物附件下载列表 */}
      <div>
        <div className="mb-1 flex items-center gap-1.5 text-[11px] font-semibold text-slate-700">
          <Download className="h-3 w-3 text-emerald-600" />
          {isZh
            ? `产物附件（${artifacts.length}）`
            : `Artifacts (${artifacts.length})`}
        </div>
        {artifacts.length > 0 ? (
          <div className="space-y-1.5">
            {artifacts.map((artifact, idx) => {
              const href = artifactDownloadUrl(projectId, sessionId, artifact);
              return (
                <div
                  key={`${artifact.filename}-${idx}`}
                  className="flex items-center gap-2 rounded-md border border-border bg-slate-50 px-2.5 py-1.5"
                >
                  <FileText className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
                  <span
                    className="min-w-0 flex-1 truncate font-mono text-[11.5px] text-slate-700"
                    title={artifact.filename}
                  >
                    {artifact.filename}
                  </span>
                  {artifact.size !== undefined && artifact.size !== null && (
                    <span className="shrink-0 text-[10.5px] text-muted-foreground">
                      {formatBytes(artifact.size)}
                    </span>
                  )}
                  <a
                    href={href}
                    download={artifact.filename}
                    className="inline-flex h-6 shrink-0 items-center gap-1 rounded-md border border-emerald-200 bg-emerald-50 px-2 text-[11px] font-medium text-emerald-700 transition hover:bg-emerald-100"
                  >
                    <Download className="h-3 w-3" />
                    {isZh ? "下载" : "Download"}
                  </a>
                </div>
              );
            })}
          </div>
        ) : (
          <p className="rounded-md border border-dashed border-border px-3 py-2 text-[11px] text-muted-foreground">
            {isZh ? "本次会话没有产物附件。" : "No artifact attachments in this session."}
          </p>
        )}
      </div>

      {/* 多轮对话记录（若后端返回 messages） */}
      {messages.length > 0 && (
        <details className="rounded-md border border-border bg-slate-50 px-3 py-2">
          <summary className="cursor-pointer text-[11px] font-semibold text-slate-700">
            {isZh ? `对话记录（${messages.length} 条）` : `Conversation (${messages.length})`}
          </summary>
          <div className="mt-2 space-y-2">
            {messages.map((m, idx) => (
              <div key={idx} className="space-y-0.5">
                <div className="text-[10.5px] font-semibold uppercase text-slate-500">
                  {m.role}
                  {typeof m.duration_ms === "number" ? ` · ${m.duration_ms} ms` : ""}
                </div>
                <pre className="whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-slate-700">
                  {m.content}
                </pre>
                {(m.files?.length || 0) > 0 && (
                  <div className="flex flex-wrap gap-1">
                    {m.files!.map((f, i) => (
                      <span
                        key={`${f.filename}-${i}`}
                        className="inline-flex max-w-[180px] items-center gap-1 rounded-full border border-border bg-white px-1.5 py-0.5 text-[10px]"
                      >
                        <Paperclip className="h-2.5 w-2.5 shrink-0" />
                        <span className="truncate">{f.filename}</span>
                      </span>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        </details>
      )}

      {/* 继续追问（同会话多轮） */}
      {sessionId && (
        <div className="space-y-1.5 border-t border-border pt-2.5">
          <div className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-700">
            <MessageSquare className="h-3 w-3 text-primary" />
            {isZh
              ? "继续追问（同会话多轮，POST .../sessions/{session_id}/messages）"
              : "Follow-up in the same session (POST .../sessions/{session_id}/messages)"}
          </div>
          <Textarea
            rows={2}
            value={followUpInput}
            disabled={sendingFollowUp}
            onChange={(e) => setFollowUpInput(e.target.value)}
            placeholder={
              isZh
                ? "基于上一条结果继续追问或追加要求，例如：把结论整理成表格并导出 Markdown"
                : "Ask a follow-up based on the previous result, e.g. export the conclusion as Markdown"
            }
            className="min-h-[56px] text-xs"
          />
          <FileAttachmentPicker
            id={`followup-files-${sessionId}`}
            files={followUpFiles}
            onChange={setFollowUpFiles}
            isZh={isZh}
            disabled={sendingFollowUp}
            compact
          />
          <div className="flex items-center justify-end gap-2">
            <Button
              type="button"
              size="sm"
              disabled={
                sendingFollowUp || (!followUpInput.trim() && followUpFiles.length === 0)
              }
              onClick={() => void handleSendFollowUp()}
            >
              {sendingFollowUp ? <Loader2 className="animate-spin" /> : <Send />}
              {sendingFollowUp
                ? isZh
                  ? "发送中..."
                  : "Sending..."
                : isZh
                  ? "发送追问"
                  : "Send Follow-up"}
            </Button>
          </div>
          {followUpError && (
            <div className="rounded-md border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-[11px] text-rose-700">
              {followUpError}
            </div>
          )}
        </div>
      )}
    </div>
  );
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
  const [invokeFiles, setInvokeFiles] = useState<File[]>([]);
  const [invokeAsync, setInvokeAsync] = useState(false);
  const [invoking, setInvoking] = useState(false);
  const [invokeError, setInvokeError] = useState<string | null>(null);
  const [currentSession, setCurrentSession] = useState<ProjectSessionRecord | null>(null);
  const [recentSessions, setRecentSessions] = useState<ProjectSessionRecord[]>([]);
  const [loadingSessions, setLoadingSessions] = useState(false);
  const [sessionsError, setSessionsError] = useState<string | null>(null);
  const [loadingSessionId, setLoadingSessionId] = useState<string | null>(null);
  const pollTokenRef = useRef(0);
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

  const refreshRecentSessions = async () => {
    setLoadingSessions(true);
    setSessionsError(null);
    try {
      const res = await fetch(`/api/projects/${project.id}/sessions`, { cache: "no-store" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      const list = Array.isArray(data.sessions)
        ? (data.sessions as ProjectSessionRecord[])
        : [];
      setRecentSessions(list);
    } catch (err) {
      setSessionsError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoadingSessions(false);
    }
  };

  const fetchSessionDetail = async (sessionId: string): Promise<ProjectSessionRecord> => {
    const res = await fetch(
      `/api/projects/${project.id}/sessions/${encodeURIComponent(sessionId)}`,
      { cache: "no-store" },
    );
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    return normalizeSessionPayload(data as Record<string, unknown>, { session_id: sessionId });
  };

  /** 轮询会话直到 completed / failed（每 1.5s），token 变化或组件切换项目时自动停止 */
  const pollSessionUntilDone = async (sessionId: string, token: number) => {
    const maxAttempts = 1200; // 约 30 分钟上限
    for (let i = 0; i < maxAttempts; i += 1) {
      if (pollTokenRef.current !== token) return;
      await sleep(1500);
      if (pollTokenRef.current !== token) return;
      try {
        const detail = await fetchSessionDetail(sessionId);
        if (pollTokenRef.current !== token) return;
        setCurrentSession(detail);
        setRecentSessions((prev) => {
          const idx = prev.findIndex((s) => s.session_id === sessionId);
          if (idx === -1) return [detail, ...prev];
          const next = [...prev];
          next[idx] = detail;
          return next;
        });
        if (!isSessionActive(detail.status)) {
          void refreshRecentSessions();
          return;
        }
      } catch {
        // 单次轮询失败不中断，下个周期重试
      }
    }
  };

  const handleTestInvoke = async () => {
    if ((!invokeInput.trim() && invokeFiles.length === 0) || invoking) return;
    const token = pollTokenRef.current + 1;
    pollTokenRef.current = token;
    setInvoking(true);
    setInvokeError(null);
    setCurrentSession(null);
    try {
      const form = new FormData();
      form.append("input", invokeInput.trim());
      for (const f of invokeFiles) form.append("files", f, f.name);
      form.append("async_mode", invokeAsync ? "true" : "false");
      const res = await fetch(`/api/projects/${project.id}/invoke`, {
        method: "POST",
        body: form,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      const session = normalizeSessionPayload(data as Record<string, unknown>, {
        input: invokeInput.trim(),
        input_files: invokeFiles.map((f) => ({ filename: f.name, size: f.size })),
        status: res.status === 202 ? "queued" : "completed",
      });
      if (!session.session_id) {
        throw new Error(isZh ? "响应缺少 session_id" : "Response is missing session_id");
      }
      setCurrentSession(session);
      setInvokeInput("");
      setInvokeFiles([]);
      void refreshRecentSessions();
      if (isSessionActive(session.status)) {
        setInvoking(false);
        void pollSessionUntilDone(session.session_id, token);
        return;
      }
    } catch (err) {
      setInvokeError(err instanceof Error ? err.message : String(err));
    } finally {
      setInvoking(false);
    }
  };

  const handleOpenSession = async (sessionId: string) => {
    if (loadingSessionId) return;
    setLoadingSessionId(sessionId);
    setInvokeError(null);
    try {
      const detail = await fetchSessionDetail(sessionId);
      setCurrentSession(detail);
      if (isSessionActive(detail.status)) {
        const token = pollTokenRef.current + 1;
        pollTokenRef.current = token;
        void pollSessionUntilDone(detail.session_id, token);
      }
    } catch (err) {
      setInvokeError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoadingSessionId(null);
    }
  };

  // 守候模式下加载最近会话列表；切换项目/模式时重置会话状态
  useEffect(() => {
    pollTokenRef.current += 1;
    setCurrentSession(null);
    setInvokeError(null);
    setRecentSessions([]);
    setSessionsError(null);
    if (project.execution_mode !== "standby") return;
    void refreshRecentSessions();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project.id, project.execution_mode]);

  // 组件卸载时停止轮询
  useEffect(() => {
    return () => {
      pollTokenRef.current += 1;
    };
  }, []);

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
  const origin = typeof window !== "undefined" ? window.location.origin : "";
  const apiBase = `${origin}/api/projects/${project.id}`;
  const invokeUrl = `${apiBase}/invoke`;
  const authKey =
    standbyKey ||
    (project.standby_api_key_prefix ? `${project.standby_api_key_prefix}...` : "<YOUR_STANDBY_KEY>");
  // Tab 1: multipart 文字 + 文件
  const curlMultipartSnippet = [
    `curl -X POST '${invokeUrl}' \\`,
    `  -H 'Authorization: Bearer ${authKey}' \\`,
    `  -F 'input=请分析附件内容并给出结论与建议' \\`,
    `  -F 'files=@report.docx' \\`,
    `  -F 'files=@data.xlsx' \\`,
    `  -F 'async_mode=false'`,
  ].join("\n");
  // Tab 2: JSON 调用（支持异步）+ 查询会话 + 下载产物
  const curlJsonSnippet = [
    `# 1) 提交任务（async_mode=true 立即返回 202 与 session_id）`,
    `curl -X POST '${invokeUrl}' \\`,
    `  -H 'Authorization: Bearer ${authKey}' \\`,
    `  -H 'Content-Type: application/json' \\`,
    `  -d '{`,
    `    "input": "请分析附件并输出 Markdown 报告",`,
    `    "files": [{"filename": "report.docx", "content_base64": "<BASE64>", "content_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}],`,
    `    "async_mode": true`,
    `  }'`,
    ``,
    `# 2) 轮询会话状态：queued / running -> completed / failed`,
    `curl '${apiBase}/sessions/{session_id}' \\`,
    `  -H 'Authorization: Bearer ${authKey}'`,
    ``,
    `# 3) 下载 Agent 产物附件（Content-Disposition: attachment）`,
    `curl -OJ '${apiBase}/sessions/{session_id}/artifacts/{filename}' \\`,
    `  -H 'Authorization: Bearer ${authKey}'`,
    ``,
    `# 4) 同会话多轮追问`,
    `curl -X POST '${apiBase}/sessions/{session_id}/messages' \\`,
    `  -H 'Authorization: Bearer ${authKey}' \\`,
    `  -F 'input=基于上面的结论再补充风险清单' \\`,
    `  -F 'files=@extra.pdf'`,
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

            {/* API 端点与调用示例 */}
            <div className="space-y-1.5">
              <Label className="flex items-center gap-1.5 text-xs font-semibold">
                <Terminal className="h-3.5 w-3.5 text-primary" />
                {isZh ? "API 端点与调用示例" : "API Endpoints & Examples"}
              </Label>
              <Tabs defaultValue="multipart" className="w-full">
                <TabsList className="h-auto flex-wrap justify-start gap-1 bg-slate-100 p-1">
                  <TabsTrigger
                    value="multipart"
                    className="h-6 px-2.5 text-[11px] font-semibold"
                  >
                    {isZh ? "发送文字 + 文件（multipart/form-data）" : "Text + Files (multipart/form-data)"}
                  </TabsTrigger>
                  <TabsTrigger value="json" className="h-6 px-2.5 text-[11px] font-semibold">
                    {isZh ? "JSON 调用（支持异步）" : "JSON + Async"}
                  </TabsTrigger>
                </TabsList>

                <TabsContent value="multipart" className="space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[11px] text-muted-foreground">
                      {isZh
                        ? "一次请求发送指令文字与多个附件，同步返回 Agent 文字输出与产物列表。"
                        : "Send text + multiple files in one request; returns agent text output and artifacts."}
                    </span>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="h-7 shrink-0 px-2"
                      onClick={() => void handleCopy("curl-multipart", curlMultipartSnippet)}
                    >
                      {copiedField === "curl-multipart" ? (
                        <Check className="h-3.5 w-3.5 text-emerald-600" />
                      ) : (
                        <Copy className="h-3.5 w-3.5" />
                      )}
                      {copiedField === "curl-multipart"
                        ? isZh
                          ? "已复制"
                          : "Copied"
                        : isZh
                          ? "复制"
                          : "Copy"}
                    </Button>
                  </div>
                  <pre className="overflow-x-auto rounded-md border border-border bg-slate-900 px-3 py-2.5 font-mono text-[11px] leading-relaxed text-slate-100">
                    {curlMultipartSnippet}
                  </pre>
                </TabsContent>

                <TabsContent value="json" className="space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[11px] text-muted-foreground">
                      {isZh
                        ? "支持 JSON + base64 附件与 async_mode 异步会话；异步时轮询会话状态，完成后下载产物。"
                        : "JSON + base64 files with async_mode; poll session status, then download artifacts."}
                    </span>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="h-7 shrink-0 px-2"
                      onClick={() => void handleCopy("curl-json", curlJsonSnippet)}
                    >
                      {copiedField === "curl-json" ? (
                        <Check className="h-3.5 w-3.5 text-emerald-600" />
                      ) : (
                        <Copy className="h-3.5 w-3.5" />
                      )}
                      {copiedField === "curl-json"
                        ? isZh
                          ? "已复制"
                          : "Copied"
                        : isZh
                          ? "复制"
                          : "Copy"}
                    </Button>
                  </div>
                  <pre className="overflow-x-auto rounded-md border border-border bg-slate-900 px-3 py-2.5 font-mono text-[11px] leading-relaxed text-slate-100">
                    {curlJsonSnippet}
                  </pre>
                </TabsContent>
              </Tabs>
            </div>

            {/* 在线试调（支持文字 + 附件上传） */}
            <div className="space-y-2.5">
              <Label htmlFor="standby-invoke-input" className="text-xs font-semibold">
                {isZh
                  ? "在线试调（支持文字 + 附件上传）"
                  : "Test Invoke (text + file attachments)"}
              </Label>
              <Textarea
                id="standby-invoke-input"
                rows={3}
                value={invokeInput}
                onChange={(e) => setInvokeInput(e.target.value)}
                disabled={invoking}
                placeholder={
                  isZh
                    ? "输入要发送给该守候 Agent 的指令，例如：请分析附件并给出结论与建议"
                    : "Enter the instruction to send to this standby agent, e.g. analyze the attached files"
                }
                className="min-h-[72px] text-xs leading-relaxed"
              />
              <FileAttachmentPicker
                id="standby-invoke-files"
                files={invokeFiles}
                onChange={setInvokeFiles}
                isZh={isZh}
                disabled={invoking}
              />
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-border bg-slate-50 px-3 py-2">
                <label
                  htmlFor="standby-async-switch"
                  className="flex cursor-pointer items-center gap-2 text-[11.5px] text-slate-700"
                >
                  <Switch
                    id="standby-async-switch"
                    checked={invokeAsync}
                    disabled={invoking}
                    onCheckedChange={setInvokeAsync}
                  />
                  <span className="font-medium">
                    {isZh ? "异步会话模式（async_mode）" : "Async session mode (async_mode)"}
                  </span>
                  <span className="text-[11px] text-muted-foreground">
                    {invokeAsync
                      ? isZh
                        ? "提交后立即返回 session_id，自动轮询至完成"
                        : "Returns session_id immediately; auto-polls until done"
                      : isZh
                        ? "同步等待 Agent 执行完成并直接返回结果"
                        : "Waits synchronously and returns the result"}
                  </span>
                </label>
                <Button
                  type="button"
                  size="sm"
                  disabled={invoking || (!invokeInput.trim() && invokeFiles.length === 0)}
                  onClick={() => void handleTestInvoke()}
                >
                  {invoking ? <Loader2 className="animate-spin" /> : <Send />}
                  {invoking
                    ? isZh
                      ? "执行中..."
                      : "Running..."
                    : isZh
                      ? "发送 / Invoke"
                      : "Send / Invoke"}
                </Button>
              </div>
              {invokeError && (
                <div className="rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
                  {invokeError}
                </div>
              )}
              {currentSession && (
                <SessionViewerCard
                  key={currentSession.session_id}
                  projectId={project.id}
                  session={currentSession}
                  isZh={isZh}
                  onSessionChange={setCurrentSession}
                  onRefreshList={() => void refreshRecentSessions()}
                />
              )}
            </div>

            {/* 最近会话与产物 */}
            <div className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Label className="flex items-center gap-1.5 text-xs font-semibold">
                  <History className="h-3.5 w-3.5 text-primary" />
                  {isZh ? "最近会话与产物" : "Recent Sessions & Artifacts"}
                </Label>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="h-7 px-2 text-[11px]"
                  disabled={loadingSessions}
                  onClick={() => void refreshRecentSessions()}
                >
                  {loadingSessions ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <RotateCw className="h-3.5 w-3.5" />
                  )}
                  {isZh ? "刷新" : "Refresh"}
                </Button>
              </div>
              {sessionsError && (
                <div className="rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-[11.5px] text-rose-700">
                  {sessionsError}
                </div>
              )}
              {!sessionsError && recentSessions.length === 0 ? (
                <p className="rounded-md border border-dashed border-border px-3 py-3 text-[11.5px] text-muted-foreground">
                  {loadingSessions
                    ? isZh
                      ? "加载会话列表..."
                      : "Loading sessions..."
                    : isZh
                      ? "暂无会话记录。通过上方在线试调或外部 API 调用后，会话与产物会出现在这里。"
                      : "No sessions yet. Sessions created via Test Invoke or the external API will appear here."}
                </p>
              ) : (
                <div className="space-y-1.5">
                  {recentSessions.map((s) => {
                    const selected = currentSession?.session_id === s.session_id;
                    const loadingThis = loadingSessionId === s.session_id;
                    const status = (s.status || "").toLowerCase();
                    const inputFilesCount = s.input_files?.length || 0;
                    const artifactsCount = s.artifacts?.length || 0;
                    const previewInput = s.input || s.summary || "";
                    return (
                      <button
                        key={s.session_id}
                        type="button"
                        disabled={loadingThis}
                        onClick={() => void handleOpenSession(s.session_id)}
                        className={cn(
                          "w-full rounded-md border px-3 py-2 text-left text-xs transition",
                          selected
                            ? "border-emerald-400 bg-emerald-50/60"
                            : "border-border bg-slate-50 hover:border-slate-300 hover:bg-white",
                        )}
                      >
                        <div className="flex flex-wrap items-center gap-1.5">
                          {loadingThis ? (
                            <Loader2 className="h-3 w-3 animate-spin text-emerald-600" />
                          ) : null}
                          <span
                            className="max-w-[180px] truncate font-mono text-[10.5px] text-slate-600"
                            title={s.session_id}
                          >
                            {s.session_id}
                          </span>
                          <Badge
                            variant={statusBadgeVariant(status)}
                            className="px-1.5 py-0 text-[9.5px] uppercase"
                          >
                            {status || "unknown"}
                          </Badge>
                          {s.engine_used && (
                            <Badge variant="outline" className="px-1.5 py-0 font-mono text-[9.5px]">
                              {s.engine_used}
                            </Badge>
                          )}
                          <span className="ml-auto shrink-0 text-[10.5px] text-muted-foreground">
                            {formatSessionTime(s.created_at || s.updated_at)}
                          </span>
                        </div>
                        <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-slate-600">
                          <span className="min-w-0 flex-1 truncate">
                            {previewInput || (
                              <span className="text-muted-foreground">
                                {isZh ? "（无输入文字）" : "(no input text)"}
                              </span>
                            )}
                          </span>
                          <span className="inline-flex shrink-0 items-center gap-1 text-[10.5px] text-muted-foreground">
                            <Paperclip className="h-3 w-3" />
                            {inputFilesCount}
                          </span>
                          <span className="inline-flex shrink-0 items-center gap-1 text-[10.5px] text-emerald-700">
                            <Download className="h-3 w-3" />
                            {artifactsCount}
                          </span>
                          {typeof s.duration_ms === "number" && (
                            <span className="inline-flex shrink-0 items-center gap-1 text-[10.5px] text-muted-foreground">
                              <Clock className="h-3 w-3" />
                              {s.duration_ms} ms
                            </span>
                          )}
                        </div>
                      </button>
                    );
                  })}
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
