"use client";

import { FormEvent, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Copy,
  Cpu,
  Plus,
  Terminal,
  Trash2,
  X,
} from "lucide-react";
import { useI18n } from "@/i18n/I18nProvider";
import type { RunnerRecord } from "@/types/patrol";

interface RunnersViewProps {
  runners: RunnerRecord[];
  onRefresh: () => void;
}

export function RunnersView({ runners, onRefresh }: RunnersViewProps) {
  const { locale } = useI18n();
  const isZh = locale === "zh";

  const [showCreate, setShowCreate] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [creating, setCreating] = useState(false);
  const [createdToken, setCreatedToken] = useState<{
    runner: RunnerRecord;
    token: string;
  } | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const serverOrigin =
    typeof window !== "undefined" ? window.location.origin : "http://localhost:3000";

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setCreating(true);
    setErrorMsg(null);
    try {
      const res = await fetch("/api/runners", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: name.trim(), description: description.trim() }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setCreatedToken({ runner: data.runner, token: data.token });
      setShowCreate(false);
      setName("");
      setDescription("");
      onRefresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setCreating(false);
    }
  };

  const handleDelete = async (id: number) => {
    setErrorMsg(null);
    try {
      const res = await fetch(`/api/runners/${id}`, { method: "DELETE" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      onRefresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const copyText = async (key: string, text: string) => {
    await navigator.clipboard.writeText(text);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 2000);
  };

  const statusPill = (status: RunnerRecord["status"]) => {
    if (status === "online") {
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
          <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
          {isZh ? "在线" : "Online"}
        </span>
      );
    }
    if (status === "offline") {
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full bg-rose-50 px-2 py-0.5 text-[11px] font-semibold text-rose-700">
          <span className="h-1.5 w-1.5 rounded-full bg-rose-500" />
          {isZh ? "离线" : "Offline"}
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-600">
        <span className="h-1.5 w-1.5 rounded-full bg-slate-400" />
        {isZh ? "待接入" : "Pending"}
      </span>
    );
  };

  const dockerCmd = createdToken
    ? `docker run -d --name inno-scout-runner-${createdToken.runner.id} --restart unless-stopped inno-scout:latest runner --server ${serverOrigin} --token ${createdToken.token}`
    : "";

  const cliCmd = createdToken
    ? `uv run inno-scout runner --server ${serverOrigin} --token ${createdToken.token}`
    : "";

  return (
    <div className="mx-auto max-w-5xl px-5 py-5">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-bold text-[#1d1729]">
            {isZh ? "Target Runners（远程执行节点）" : "Target Runners"}
          </h2>
          <p className="mt-0.5 text-xs text-[#6e6580]">
            {isZh
              ? "部署在目标内网/VPC/K8s 中的轻量采集节点，单向出网拉取巡查任务并上报观测，无需开放入站端口。"
              : "Lightweight probe agents deployed inside target VPCs/clusters. Outbound-only pull architecture with zero inbound ports required."}
          </p>
        </div>
        <button
          type="button"
          onClick={() => setShowCreate(true)}
          className="inline-flex h-8 items-center gap-1.5 rounded-md bg-[#2563eb] px-3.5 text-xs font-semibold text-white shadow-xs hover:bg-[#1d4ed8]"
        >
          <Plus className="h-3.5 w-3.5" />
          {isZh ? "注册 Runner" : "Register Runner"}
        </button>
      </div>

      {errorMsg && (
        <div className="mb-4 flex items-center gap-2 rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      {runners.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-[#d9d5e3] bg-[#faf9fc] px-6 py-16 text-center">
          <div className="mb-3 grid h-11 w-11 place-items-center rounded-xl bg-[#eff6ff] text-[#2563eb]">
            <Cpu className="h-6 w-6" />
          </div>
          <div className="text-sm font-bold text-[#1d1729]">
            {isZh ? "尚未注册远程 Target Runner" : "No Target Runners registered"}
          </div>
          <p className="mt-1 max-w-md text-xs text-[#6e6580]">
            {isZh
              ? "如果目标服务位于隔离内网或独立 VPC，注册一个 Runner 并在目标环境运行一条 docker run 命令即可打通巡查。"
              : "Register a runner and launch it inside your private network with a single docker run command."}
          </p>
          <button
            type="button"
            onClick={() => setShowCreate(true)}
            className="mt-4 inline-flex items-center gap-1.5 rounded-md bg-[#2563eb] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1d4ed8]"
          >
            <Plus className="h-3.5 w-3.5" />
            {isZh ? "注册第一个 Runner" : "Register First Runner"}
          </button>
        </div>
      ) : (
        <div className="overflow-hidden rounded-md border border-[#e2dfec] bg-white">
          <div className="grid grid-cols-[1.2fr_100px_1fr_1fr_140px_48px] border-b border-[#e6e4ec] bg-[#faf9fc] px-4 py-2 text-[11px] font-semibold text-[#6e6580]">
            <div>{isZh ? "节点名称" : "Runner"}</div>
            <div>{isZh ? "状态" : "Status"}</div>
            <div>{isZh ? "主机名 / 版本" : "Host / Version"}</div>
            <div>{isZh ? "采集能力" : "Capabilities"}</div>
            <div className="text-right">{isZh ? "最后心跳" : "Last Heartbeat"}</div>
            <div />
          </div>
          <div className="divide-y divide-[#efedf5]">
            {runners.map((r) => (
              <div
                key={r.id}
                className="grid grid-cols-[1.2fr_100px_1fr_1fr_140px_48px] items-center px-4 py-3 text-xs hover:bg-[#faf9fc]"
              >
                <div className="min-w-0 pr-3">
                  <div className="truncate font-semibold text-[#1d1729]">{r.name}</div>
                  {r.description && (
                    <div className="truncate text-[11px] text-[#6e6580]">{r.description}</div>
                  )}
                </div>
                <div>{statusPill(r.status)}</div>
                <div className="truncate font-mono text-[11px] text-[#4b4259]">
                  {r.hostname ? `${r.hostname} (${r.version || "v0"})` : "-"}
                </div>
                <div className="flex flex-wrap gap-1">
                  {r.capabilities.length > 0 ? (
                    r.capabilities.map((c) => (
                      <span
                        key={c}
                        className="rounded bg-[#eff6ff] px-1.5 py-0.5 font-mono text-[10px] text-[#1d4ed8]"
                      >
                        {c}
                      </span>
                    ))
                  ) : (
                    <span className="text-[#8b829c]">-</span>
                  )}
                </div>
                <div className="text-right text-[11px] text-[#6e6580]">
                  {r.last_seen_at
                    ? new Date(r.last_seen_at).toLocaleString(isZh ? "zh-CN" : "en-US", {
                        hour12: false,
                      })
                    : "-"}
                </div>
                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={() => void handleDelete(r.id)}
                    className="rounded p-1 text-[#9c94ad] hover:bg-rose-50 hover:text-rose-600"
                    title={isZh ? "删除节点" : "Delete runner"}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 注册 Runner 弹窗 */}
      {showCreate && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-[#1d1729]/30 p-4"
          onClick={() => setShowCreate(false)}
        >
          <form
            onSubmit={handleCreate}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md space-y-4 rounded-xl border border-[#e2dfec] bg-white p-5 shadow-xl"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-[#1d1729]">
                {isZh ? "注册新的 Target Runner" : "Register Target Runner"}
              </h3>
              <button
                type="button"
                onClick={() => setShowCreate(false)}
                className="rounded p-1 text-[#6e6580] hover:bg-[#f4f2f8]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-[#3e3446]">
                {isZh ? "节点名称" : "Runner Name"}
              </label>
              <input
                type="text"
                required
                autoFocus
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder={isZh ? "例如：prod-vpc-shanghai" : "e.g. prod-vpc-us-east"}
                className="w-full rounded-md border border-[#d9d5e3] px-3 py-2 text-xs outline-none focus:border-[#2563eb]"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-[#3e3446]">
                {isZh ? "环境说明（可选）" : "Description (optional)"}
              </label>
              <input
                type="text"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder={isZh ? "例如：生产环境 K8s 集群内网探针" : "e.g. Production K8s cluster probe"}
                className="w-full rounded-md border border-[#d9d5e3] px-3 py-2 text-xs outline-none focus:border-[#2563eb]"
              />
            </div>

            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowCreate(false)}
                className="rounded-md border border-[#d9d5e3] bg-white px-3 py-1.5 text-xs font-medium text-[#3e3446]"
              >
                {isZh ? "取消" : "Cancel"}
              </button>
              <button
                type="submit"
                disabled={creating}
                className="rounded-md bg-[#2563eb] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1d4ed8] disabled:opacity-60"
              >
                {creating ? (isZh ? "创建中..." : "Creating...") : isZh ? "生成部署命令" : "Generate Token"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* 一次性 Token 与部署命令弹窗 */}
      {createdToken && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#1d1729]/30 p-4">
          <div className="w-full max-w-xl space-y-4 rounded-xl border border-[#e2dfec] bg-white p-5 shadow-xl">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-bold text-[#1d1729]">
                <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                {isZh ? `Runner「${createdToken.runner.name}」已创建` : `Runner "${createdToken.runner.name}" Created`}
              </div>
              <button
                type="button"
                onClick={() => setCreatedToken(null)}
                className="rounded p-1 text-[#6e6580] hover:bg-[#f4f2f8]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              {isZh
                ? "请立即复制下方 Token 或部署命令，关闭弹窗后将无法再次查看明文 Token。"
                : "Copy this token or command now. For security, the plaintext token will not be shown again."}
            </div>

            <div>
              <div className="mb-1 flex items-center justify-between text-xs font-semibold text-[#3e3446]">
                <span className="inline-flex items-center gap-1">
                  <Terminal className="h-3.5 w-3.5 text-[#2563eb]" />
                  {isZh ? "方式一：Docker 一键部署（推荐）" : "Option 1: Docker Run (Recommended)"}
                </span>
                <button
                  type="button"
                  onClick={() => void copyText("docker", dockerCmd)}
                  className="inline-flex items-center gap-1 text-[11px] font-medium text-[#2563eb] hover:underline"
                >
                  <Copy className="h-3 w-3" />
                  {copiedKey === "docker" ? (isZh ? "已复制" : "Copied") : isZh ? "复制命令" : "Copy"}
                </button>
              </div>
              <pre className="overflow-x-auto rounded-md border border-[#e2dfec] bg-[#faf9fc] p-3 font-mono text-[11px] text-[#1d1729]">
                {dockerCmd}
              </pre>
            </div>

            <div>
              <div className="mb-1 flex items-center justify-between text-xs font-semibold text-[#3e3446]">
                <span>{isZh ? "方式二：Python CLI 启动" : "Option 2: Python CLI"}</span>
                <button
                  type="button"
                  onClick={() => void copyText("cli", cliCmd)}
                  className="inline-flex items-center gap-1 text-[11px] font-medium text-[#2563eb] hover:underline"
                >
                  <Copy className="h-3 w-3" />
                  {copiedKey === "cli" ? (isZh ? "已复制" : "Copied") : isZh ? "复制命令" : "Copy"}
                </button>
              </div>
              <pre className="overflow-x-auto rounded-md border border-[#e2dfec] bg-[#faf9fc] p-3 font-mono text-[11px] text-[#1d1729]">
                {cliCmd}
              </pre>
            </div>

            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => setCreatedToken(null)}
                className="rounded-md bg-[#2563eb] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1d4ed8]"
              >
                {isZh ? "完成" : "Done"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
