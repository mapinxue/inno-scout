"use client";

import { ChangeEvent, useCallback, useEffect, useRef, useState } from "react";
import {
  BookOpen,
  CheckCircle2,
  Download,
  FileSignature,
  FileText,
  Loader2,
  RefreshCw,
  ShieldAlert,
  Trash2,
  Upload,
} from "lucide-react";
import { useI18n } from "@/i18n/I18nProvider";
import { KnowledgeMountPicker } from "./KnowledgeMountPicker";
import type {
  ContractAuditItem,
  ContractQueueSnapshot,
  ContractReviewRecord,
  ContractReviewReport,
  ContractRiskItem,
  ContractRuntimeInfo,
  ContractSandboxStatus,
} from "@/types/contracts";

const SEVERITY_BADGE: Record<string, string> = {
  high: "border-[#f7c6c6] bg-[#fde8e8] text-[#b42318]",
  medium: "border-[#f5d9a8] bg-[#fef3c7] text-[#b54708]",
  low: "border-[#c7d9fb] bg-[#eaf2ff] text-[#1d4ed8]",
  none: "border-[#b7e6c8] bg-[#ecfdf3] text-[#067647]",
};

const STATUS_BADGE: Record<string, string> = {
  pending: "border-[#e6e4ec] bg-[#f6f5f9] text-[#5f5670]",
  queued: "border-[#d9c7fb] bg-[#f3ecff] text-[#6d28d9]",
  running: "border-[#c7d9fb] bg-[#eff6ff] text-[#2563eb]",
  completed: "border-[#b7e6c8] bg-[#ecfdf3] text-[#067647]",
  failed: "border-[#f7c6c6] bg-[#fde8e8] text-[#b42318]",
};

const TOPIC_LABEL: Record<string, string> = {
  payment: "付款",
  liability: "违约与责任",
  termination: "解除与终止",
  ip: "知识产权",
  confidentiality: "保密",
  compliance: "合规",
  dispute: "争议解决",
  other: "其他",
};

interface ContractDetail {
  review: ContractReviewRecord;
  report: ContractReviewReport | null;
  audit: ContractAuditItem[];
}

function readFileAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("读取文件失败"));
    reader.readAsDataURL(file);
  });
}

function triggerDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

function formatTime(iso: string | null): string {
  if (!iso) return "-";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString();
}

export function ContractsView() {
  const { locale } = useI18n();
  const isZh = locale === "zh";

  const [runtimes, setRuntimes] = useState<ContractRuntimeInfo[]>([]);
  const [reviews, setReviews] = useState<ContractReviewRecord[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<ContractDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);

  const [title, setTitle] = useState("");
  const [runtime, setRuntime] = useState("builtin");
  const [knowledgeMounts, setKnowledgeMounts] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [queueInfo, setQueueInfo] = useState<{
    queue: ContractQueueSnapshot;
    sandbox: ContractSandboxStatus;
  } | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const loadRuntimes = useCallback(async () => {
    try {
      const resp = await fetch("/api/contracts/runtimes", { cache: "no-store" });
      if (!resp.ok) return;
      const data = await resp.json();
      const list: ContractRuntimeInfo[] = data.runtimes || [];
      setRuntimes(list);
      setRuntime((prev) => {
        const current = list.find((item) => item.kind === prev);
        if (current && current.available) return prev;
        const fallback = list.find((item) => item.available) || list[0];
        return fallback ? fallback.kind : prev;
      });
    } catch {
      // ignore
    }
  }, []);

  const loadReviews = useCallback(async () => {
    try {
      const resp = await fetch("/api/contracts/reviews?limit=50", { cache: "no-store" });
      if (!resp.ok) return;
      const data = await resp.json();
      setReviews(data.reviews || []);
    } catch {
      // ignore
    }
  }, []);

  const loadQueue = useCallback(async () => {
    try {
      const resp = await fetch("/api/contracts/queue", { cache: "no-store" });
      if (!resp.ok) return;
      setQueueInfo((await resp.json()) as { queue: ContractQueueSnapshot; sandbox: ContractSandboxStatus });
    } catch {
      // ignore
    }
  }, []);

  const loadDetail = useCallback(async (id: number) => {
    setLoadingDetail(true);
    try {
      const resp = await fetch("/api/contracts/reviews/" + id, { cache: "no-store" });
      if (!resp.ok) return;
      const data = await resp.json();
      setDetail({ review: data.review, report: data.report, audit: data.audit || [] });
    } catch {
      // ignore
    } finally {
      setLoadingDetail(false);
    }
  }, []);

  useEffect(() => {
    void loadRuntimes();
    void loadReviews();
    void loadQueue();
  }, [loadRuntimes, loadReviews, loadQueue]);

  useEffect(() => {
    if (selectedId != null) void loadDetail(selectedId);
  }, [selectedId, loadDetail]);

  // 审查进行中时自动轮询
  useEffect(() => {
    if (selectedId == null) return;
    const current = detail && detail.review.id === selectedId ? detail.review.status : "pending";
    if (current === "completed" || current === "failed") return;
    const timer = setInterval(() => {
      void loadDetail(selectedId);
      void loadReviews();
      void loadQueue();
    }, 1500);
    return () => clearInterval(timer);
  }, [selectedId, detail, loadDetail, loadReviews, loadQueue]);

  async function handleUpload() {
    const file = fileRef.current?.files?.[0];
    if (!file) {
      setError(isZh ? "请先选择合同文件（.docx / .pdf / .txt / .md）" : "Choose a contract file first");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const dataUrl = await readFileAsDataUrl(file);
      const base64 = dataUrl.includes(",") ? dataUrl.split(",")[1] : dataUrl;
      const resp = await fetch("/api/contracts/reviews", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: title.trim() || file.name.replace(/\.[^.]+$/, ""),
          filename: file.name,
          content_base64: base64,
          runtime,
          knowledge_mounts: knowledgeMounts,
        }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || "创建审查任务失败");
      setTitle("");
      setKnowledgeMounts([]);
      if (fileRef.current) fileRef.current.value = "";
      if (typeof data.queue_position === "number" && data.queue_position > 0) {
        setNotice(isZh ? "已提交，排队第 " + data.queue_position + " 位" : "Queued at position " + data.queue_position);
      } else {
        setNotice(null);
      }
      await loadReviews();
      await loadQueue();
      setSelectedId(data.review.id);
      await loadDetail(data.review.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete(id: number) {
    if (!confirm(isZh ? "确定删除这条审查记录及其交付物？" : "Delete this review and its artifacts?")) return;
    const resp = await fetch("/api/contracts/reviews/" + id, { method: "DELETE" });
    if (!resp.ok) return;
    if (selectedId === id) {
      setSelectedId(null);
      setDetail(null);
    }
    await loadReviews();
  }

  async function downloadMarkdown(id: number) {
    const resp = await fetch("/api/contracts/reviews/" + id + "/report.md", { cache: "no-store" });
    if (!resp.ok) return;
    const text = await resp.text();
    triggerDownload(new Blob([text], { type: "text/markdown;charset=utf-8" }), "contract-review-" + id + ".md");
  }

  async function downloadDocx(id: number) {
    const resp = await fetch("/api/contracts/reviews/" + id + "/annotated.json", { cache: "no-store" });
    if (!resp.ok) return;
    const json = await resp.json();
    const binary = atob(json.content_base64 || "");
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
    triggerDownload(new Blob([bytes], { type: json.media_type }), json.filename || "contract-review-" + id + ".docx");
  }

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (file && !title.trim()) setTitle(file.name.replace(/\.[^.]+$/, ""));
  }

  const report = detail?.report || null;
  const record = detail?.review || null;

  return (
    <div className="flex h-full min-h-0 flex-1 overflow-hidden">
      {/* 左栏：发起审查 + 记录列表 */}
      <div className="flex w-[380px] shrink-0 flex-col overflow-y-auto border-r border-[#e6e4ec] bg-[#fbfaff] p-4">
        <div className="rounded-xl border border-[#e6e4ec] bg-white p-4 shadow-xs">
          <div className="mb-3 flex items-center gap-2 text-[13px] font-semibold text-[#1d1729]">
            <FileSignature className="h-4 w-4 text-[#2563eb]" />
            {isZh ? "发起合同审查" : "New contract review"}
          </div>

          <label className="mb-1 block text-[11px] font-medium text-[#5f5670]">
            {isZh ? "合同标题" : "Title"}
          </label>
          <input
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            placeholder={isZh ? "例如：技术服务合同（2026）" : "e.g. Master Service Agreement"}
            className="mb-3 w-full rounded-md border border-[#dcd8e8] px-2.5 py-1.5 text-[12px] outline-none focus:border-[#2563eb]"
          />

          <label className="mb-1 block text-[11px] font-medium text-[#5f5670]">
            {isZh ? "合同文件（.docx / .pdf / .txt / .md）" : "Contract file"}
          </label>
          <input
            ref={fileRef}
            type="file"
            accept=".docx,.pdf,.txt,.md"
            onChange={handleFileChange}
            className="mb-3 w-full text-[11px] text-[#5f5670] file:mr-2 file:rounded-md file:border-0 file:bg-[#eff6ff] file:px-2 file:py-1 file:text-[11px] file:text-[#2563eb]"
          />

          <label className="mb-1 block text-[11px] font-medium text-[#5f5670]">
            {isZh ? "审查引擎（Agent Runtime）" : "Review engine"}
          </label>
          <select
            value={runtime}
            onChange={(event) => setRuntime(event.target.value)}
            className="mb-3 w-full rounded-md border border-[#dcd8e8] bg-white px-2.5 py-1.5 text-[12px] outline-none focus:border-[#2563eb]"
          >
            {runtimes.map((item) => (
              <option key={item.kind} value={item.kind} disabled={!item.available}>
                {item.label || item.kind}
                {item.available ? (item.version ? " · " + item.version.slice(0, 40) : "") : isZh ? "（不可用）" : " (unavailable)"}
              </option>
            ))}
          </select>

          {runtimes.length > 0 && (
            <div className="mb-3 space-y-0.5 text-[10px] leading-relaxed text-[#8a8299]">
              {runtimes.map((item) => (
                <div key={item.kind} className="flex items-center gap-1">
                  <span className={item.available ? "text-[#067647]" : "text-[#b42318]"}>●</span>
                  <span className="font-medium text-[#5f5670]">{item.label || item.kind}</span>
                  <span className="truncate">{item.detail}</span>
                </div>
              ))}
            </div>
          )}

          <div className="mb-3">
            <KnowledgeMountPicker
              value={knowledgeMounts}
              onChange={setKnowledgeMounts}
              compact
              title={
                isZh
                  ? "挂载审查依据（知识文件夹 / 笔记）"
                  : "Mount review context (knowledge folders / notes)"
              }
            />
          </div>

          {error && <div className="mb-2 rounded-md bg-[#fde8e8] px-2 py-1.5 text-[11px] text-[#b42318]">{error}</div>}
          {notice && <div className="mb-2 rounded-md bg-[#ecfdf3] px-2 py-1.5 text-[11px] text-[#067647]">{notice}</div>}

          <button
            type="button"
            onClick={() => void handleUpload()}
            disabled={busy}
            className="flex w-full items-center justify-center gap-1.5 rounded-md bg-[#2563eb] px-3 py-2 text-[12px] font-semibold text-white transition hover:bg-[#1d4ed8] disabled:opacity-60"
          >
            {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />}
            {busy ? (isZh ? "正在上传…" : "Uploading…") : isZh ? "上传并开始审查" : "Upload & review"}
          </button>
        </div>

        {queueInfo && (
          <div className="mb-1 mt-3 rounded-lg border border-[#e6e4ec] bg-white px-2.5 py-1.5 text-[10.5px] text-[#5f5670]">
            <span className="font-semibold text-[#1d1729]">{isZh ? "沙箱槽位" : "Sandbox"}</span>{" "}
            {isZh ? "并发上限" : "max"} {queueInfo.queue.max_concurrency} ·{" "}
            {isZh ? "执行中" : "running"} {queueInfo.queue.running.length} ·{" "}
            {isZh ? "排队中" : "queued"} {queueInfo.queue.queued.length} ·{" "}
            {queueInfo.sandbox.backend === "docker" ? "docker" : isZh ? "进程内" : "process"}
          </div>
        )}

        <div className="mb-2 mt-4 flex items-center justify-between">
          <span className="text-[12px] font-semibold text-[#1d1729]">
            {isZh ? "审查记录" : "Reviews"} <span className="text-[#8a8299]">({reviews.length})</span>
          </span>
          <button
            type="button"
            onClick={() => void loadReviews()}
            className="flex items-center gap-1 rounded-md px-1.5 py-1 text-[11px] text-[#5f5670] hover:bg-[#f0eef5]"
          >
            <RefreshCw className="h-3 w-3" /> {isZh ? "刷新" : "Refresh"}
          </button>
        </div>

        <div className="space-y-2">
          {reviews.length === 0 && (
            <div className="rounded-lg border border-dashed border-[#dcd8e8] p-4 text-center text-[11px] text-[#8a8299]">
              {isZh ? "还没有合同审查记录，上传一份合同开始吧。" : "No reviews yet. Upload a contract to start."}
            </div>
          )}
          {reviews.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setSelectedId(item.id)}
              className={
                "block w-full rounded-lg border p-2.5 text-left transition " +
                (selectedId === item.id
                  ? "border-[#2563eb] bg-[#eff6ff]"
                  : "border-[#e6e4ec] bg-white hover:border-[#c7d9fb]")
              }
            >
              <div className="flex items-center justify-between gap-2">
                <span className="truncate text-[12px] font-semibold text-[#1d1729]">
                  #{item.id} · {item.title}
                </span>
                <span className={"shrink-0 rounded-full border px-1.5 py-0.5 text-[10px] font-medium " + (STATUS_BADGE[item.status] || STATUS_BADGE.pending)}>
                  {item.status}
                </span>
              </div>
              <div className="mt-1 flex items-center gap-2 text-[10px] text-[#6e6580]">
                <span>{item.runtime}</span>
                {item.overall_risk && (
                  <span className={"rounded-full border px-1.5 py-0.5 font-semibold " + (SEVERITY_BADGE[item.overall_risk] || SEVERITY_BADGE.none)}>
                    {String(item.overall_risk).toUpperCase()}
                  </span>
                )}
                <span>
                  {isZh ? "风险" : "risks"} {item.risks_count}（{item.high_count}/{item.medium_count}/{item.low_count}）
                </span>
              </div>
              <div className="mt-0.5 text-[10px] text-[#8a8299]">{formatTime(item.created_at)}</div>
            </button>
          ))}
        </div>
      </div>

      {/* 右栏：审查详情 / 报告 */}
      <div className="min-w-0 flex-1 overflow-y-auto bg-white p-5">
        {!record && (
          <div className="flex h-full flex-col items-center justify-center gap-2 text-[#8a8299]">
            <ShieldAlert className="h-8 w-8" />
            <div className="text-[12px]">
              {isZh ? "选择左侧的审查记录查看详情，或上传一份新合同。" : "Select a review on the left, or upload a new contract."}
            </div>
          </div>
        )}

        {record && (
          <div className="space-y-4">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <h2 className="truncate text-[17px] font-bold text-[#1d1729]">
                    #{record.id} · {record.title}
                  </h2>
                  <span className={"rounded-full border px-2 py-0.5 text-[10px] font-semibold " + (STATUS_BADGE[record.status] || STATUS_BADGE.pending)}>
                    {record.status}
                  </span>
                  {record.overall_risk && (
                    <span className={"rounded-full border px-2 py-0.5 text-[10px] font-bold " + (SEVERITY_BADGE[record.overall_risk] || SEVERITY_BADGE.none)}>
                      {String(record.overall_risk).toUpperCase()}
                    </span>
                  )}
                </div>
                <div className="mt-1 text-[11px] text-[#6e6580]">
                  {record.filename} · {record.runtime} · {formatTime(record.created_at)}
                  {record.duration_ms > 0 && " · " + (record.duration_ms / 1000).toFixed(1) + "s"}
                </div>
                {(record.knowledge_mounts?.length ?? 0) > 0 && (
                  <div className="mt-1.5 flex flex-wrap items-center gap-1">
                    <BookOpen className="h-3 w-3 shrink-0 text-[#2563eb]" />
                    {record.knowledge_mounts?.map((mount) => (
                      <span
                        key={mount}
                        className="inline-flex max-w-[240px] items-center gap-1 truncate rounded-full border border-[#bfdbfe] bg-[#eff6ff] px-2 py-0.5 text-[10px] font-medium text-[#1d4ed8]"
                        title={mount}
                      >
                        {mount}
                      </span>
                    ))}
                  </div>
                )}
              </div>
              <div className="flex shrink-0 items-center gap-1.5">
                {record.status === "completed" && (
                  <>
                    <button
                      type="button"
                      onClick={() => void downloadMarkdown(record.id)}
                      className="flex items-center gap-1 rounded-md border border-[#dcd8e8] px-2 py-1 text-[11px] text-[#1d1729] hover:bg-[#f6f5f9]"
                    >
                      <Download className="h-3 w-3" /> Markdown
                    </button>
                    <button
                      type="button"
                      onClick={() => void downloadDocx(record.id)}
                      className="flex items-center gap-1 rounded-md border border-[#dcd8e8] px-2 py-1 text-[11px] text-[#1d1729] hover:bg-[#f6f5f9]"
                    >
                      <FileText className="h-3 w-3" /> {isZh ? "批注版 Word" : "Annotated .docx"}
                    </button>
                  </>
                )}
                <button
                  type="button"
                  onClick={() => void handleDelete(record.id)}
                  className="rounded-md p-1.5 text-[#8a8299] hover:bg-[#fde8e8] hover:text-[#b42318]"
                  title={isZh ? "删除" : "Delete"}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>

            {record.status === "failed" && (
              <div className="rounded-lg border border-[#f7c6c6] bg-[#fde8e8] px-3 py-2 text-[12px] text-[#b42318]">
                {isZh ? "审查失败：" : "Review failed: "} {record.error}
              </div>
            )}

            {(record.status === "pending" || record.status === "running") && (
              <div className="flex items-center gap-2 rounded-lg border border-[#c7d9fb] bg-[#eff6ff] px-3 py-2 text-[12px] text-[#2563eb]">
                <Loader2 className="h-4 w-4 animate-spin" />
                {isZh ? "Agent 正在审查合同（解析 → 专家审查 → 仲裁 → 锚点校验）…" : "Agents are reviewing the contract…"}
              </div>
            )}

            {report && (
              <>
                <div className="rounded-xl border border-[#e6e4ec] bg-[#fbfaff] p-4">
                  <div className="mb-1 text-[12px] font-semibold text-[#1d1729]">
                    {isZh ? "执行摘要" : "Executive summary"}
                  </div>
                  <p className="text-[12px] leading-relaxed text-[#3a3247]">{report.summary}</p>

                  <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-[#6e6580]">
                    <span>{isZh ? "段落" : "Paragraphs"} {report.stats.paragraphs}</span>
                    <span>{isZh ? "表格" : "Tables"} {report.stats.tables}</span>
                    <span>{isZh ? "规则" : "Rules"} {report.stats.rules_in_playbook}</span>
                    <span>{isZh ? "候选" : "Candidates"} {report.stats.candidates}</span>
                    <span>{isZh ? "通过校验" : "Validated"} {report.stats.validated}</span>
                    <span>{isZh ? "剔除" : "Rejected"} {report.stats.rejected}</span>
                    {report.stats.model && <span>{isZh ? "模型" : "Model"} {report.stats.model}</span>}
                    {(report.stats.input_tokens > 0 || report.stats.output_tokens > 0) && (
                      <span>
                        Tokens {report.stats.input_tokens}/{report.stats.output_tokens}
                      </span>
                    )}
                  </div>

                  {report.triage && (
                    <div className="mt-3 border-t border-[#f0eef5] pt-2 text-[11px] text-[#5f5670]">
                      <span className="font-medium">{isZh ? "分诊：" : "Triage: "}</span>
                      {report.triage.contract_type || "—"}
                      {report.triage.missing_clauses.length > 0 &&
                        " · " + (isZh ? "疑似缺失：" : "missing: ") + report.triage.missing_clauses.join("、")}
                    </div>
                  )}
                </div>

                <div>
                  <div className="mb-2 flex items-center justify-between">
                    <span className="text-[13px] font-semibold text-[#1d1729]">
                      {isZh ? "风险清单" : "Risks"} ({report.risks.length})
                    </span>
                    <span className="text-[10px] text-[#8a8299]">
                      {isZh ? "所有条目均已通过 paragraph_id + exact_quote 锚点校验" : "All items anchor-validated"}
                    </span>
                  </div>

                  {report.risks.length === 0 && (
                    <div className="flex items-center gap-2 rounded-lg border border-[#b7e6c8] bg-[#ecfdf3] px-3 py-2 text-[12px] text-[#067647]">
                      <CheckCircle2 className="h-4 w-4" />
                      {isZh ? "未发现需要提示的风险条目。" : "No risks flagged."}
                    </div>
                  )}

                  <div className="space-y-2.5">
                    {report.risks.map((risk: ContractRiskItem) => (
                      <div key={risk.id} className="rounded-xl border border-[#e6e4ec] bg-white p-3.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-[11px] font-mono text-[#8a8299]">{risk.id}</span>
                          <span className={"rounded-full border px-1.5 py-0.5 text-[10px] font-bold " + (SEVERITY_BADGE[risk.severity] || SEVERITY_BADGE.low)}>
                            {risk.severity.toUpperCase()}
                          </span>
                          <span className="text-[13px] font-semibold text-[#1d1729]">{risk.title}</span>
                          <span className="ml-auto rounded bg-[#f6f5f9] px-1.5 py-0.5 text-[10px] text-[#5f5670]">
                            {risk.rule_id || "—"} · {TOPIC_LABEL[risk.topic] || risk.topic}
                          </span>
                        </div>

                        <div className="mt-2 rounded-md border-l-2 border-[#2563eb] bg-[#f8faff] px-2.5 py-1.5 text-[11px] text-[#3a3247]">
                          <span className="mr-1.5 font-mono text-[10px] text-[#2563eb]">{risk.paragraph_id}</span>
                          「{risk.exact_quote}」
                        </div>

                        <div className="mt-2 grid gap-1.5 text-[11.5px] leading-relaxed text-[#3a3247]">
                          <div>
                            <span className="font-semibold text-[#5f5670]">{isZh ? "问题：" : "Issue: "}</span>
                            {risk.issue || "—"}
                          </div>
                          <div>
                            <span className="font-semibold text-[#5f5670]">{isZh ? "建议：" : "Fix: "}</span>
                            {risk.suggestion || "—"}
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                {report.rejected_risks.length > 0 && (
                  <details className="rounded-lg border border-[#f5d9a8] bg-[#fffaf0] p-3 text-[11px] text-[#b54708]">
                    <summary className="cursor-pointer font-semibold">
                      {isZh ? "已剔除的候选风险（锚点校验未通过）" : "Rejected candidates"} ({report.rejected_risks.length})
                    </summary>
                    <ul className="mt-2 space-y-1">
                      {report.rejected_risks.map((risk, index) => (
                        <li key={risk.id || index}>
                          [{risk.severity}] {risk.title} — {risk.validation_note}
                        </li>
                      ))}
                    </ul>
                  </details>
                )}

                <div className="rounded-lg border border-[#e6e4ec] p-3">
                  <div className="mb-1.5 text-[11px] font-semibold text-[#5f5670]">
                    {isZh ? "审计轨迹" : "Audit trail"}
                  </div>
                  <ol className="space-y-1 text-[10.5px] text-[#6e6580]">
                    {(detail?.audit || []).map((item) => (
                      <li key={item.id} className="flex gap-2">
                        <span className="w-[130px] shrink-0 font-mono text-[#8a8299]">{formatTime(item.created_at)}</span>
                        <span className="font-medium text-[#3a3247]">{item.event}</span>
                      </li>
                    ))}
                  </ol>
                </div>
              </>
            )}

            {loadingDetail && !report && record.status === "completed" && (
              <div className="text-[11px] text-[#8a8299]">{isZh ? "加载中…" : "Loading…"}</div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
