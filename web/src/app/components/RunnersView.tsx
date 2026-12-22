"use client";

import { FormEvent, useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Copy, Cpu, Plus, Terminal, Trash2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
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
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useI18n } from "@/i18n/I18nProvider";
import type { RunnerRecord } from "@/types/patrol";

interface RunnersViewProps {
  runners?: RunnerRecord[];
  initialRunners?: RunnerRecord[];
  onRefresh?: () => void;
}

export function RunnersView({ runners, initialRunners, onRefresh }: RunnersViewProps) {
  const { locale } = useI18n();
  const isZh = locale === "zh";

  const [localRunners, setLocalRunners] = useState<RunnerRecord[]>(
    initialRunners ?? runners ?? [],
  );
  const list = runners ?? localRunners;

  useEffect(() => {
    if (runners === undefined && initialRunners !== undefined) {
      setLocalRunners(initialRunners);
    }
  }, [initialRunners, runners]);

  const refresh = async () => {
    if (onRefresh) {
      onRefresh();
      return;
    }
    try {
      const res = await fetch("/api/runners", { cache: "no-store" });
      if (!res.ok) return;
      const data = await res.json().catch(() => ({}));
      if (Array.isArray(data.runners)) setLocalRunners(data.runners);
    } catch {
      // Silently ignore refresh failures; mutations surface their own errors.
    }
  };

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
      void refresh();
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
      void refresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const copyText = async (key: string, text: string) => {
    await navigator.clipboard.writeText(text);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 2000);
  };

  const statusBadge = (status: RunnerRecord["status"]) => {
    if (status === "online") {
      return (
        <Badge variant="success" className="gap-1.5">
          <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
          {isZh ? "在线" : "Online"}
        </Badge>
      );
    }
    if (status === "offline") {
      return (
        <Badge
          variant="outline"
          className="gap-1.5 border-transparent bg-rose-50 text-rose-700 ring-1 ring-inset ring-rose-200"
        >
          <span className="h-1.5 w-1.5 rounded-full bg-rose-500" />
          {isZh ? "离线" : "Offline"}
        </Badge>
      );
    }
    return (
      <Badge variant="secondary" className="gap-1.5">
        <span className="h-1.5 w-1.5 rounded-full bg-slate-400" />
        {isZh ? "待接入" : "Pending"}
      </Badge>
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
        <Button size="sm" onClick={() => setShowCreate(true)}>
          <Plus className="h-3.5 w-3.5" />
          {isZh ? "注册 Runner" : "Register Runner"}
        </Button>
      </div>

      {errorMsg && (
        <div className="mb-4 flex items-center gap-2 rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      {list.length === 0 ? (
        <Card className="border-dashed bg-[#faf9fc]">
          <CardContent className="flex flex-col items-center justify-center px-6 py-16 text-center">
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
            <Button className="mt-4" size="sm" onClick={() => setShowCreate(true)}>
              <Plus className="h-3.5 w-3.5" />
              {isZh ? "注册第一个 Runner" : "Register First Runner"}
            </Button>
          </CardContent>
        </Card>
      ) : (
        <Card className="overflow-hidden">
          <Table>
            <TableHeader>
              <TableRow className="bg-[#faf9fc] hover:bg-[#faf9fc]">
                <TableHead>{isZh ? "节点名称" : "Runner"}</TableHead>
                <TableHead>{isZh ? "状态" : "Status"}</TableHead>
                <TableHead>{isZh ? "主机名 / 版本" : "Host / Version"}</TableHead>
                <TableHead>{isZh ? "采集能力" : "Capabilities"}</TableHead>
                <TableHead className="text-right">
                  {isZh ? "最后心跳" : "Last Heartbeat"}
                </TableHead>
                <TableHead className="w-12" />
              </TableRow>
            </TableHeader>
            <TableBody>
              {list.map((r) => (
                <TableRow key={r.id} className="text-xs">
                  <TableCell className="min-w-0">
                    <div className="truncate font-semibold text-[#1d1729]">{r.name}</div>
                    {r.description && (
                      <div className="truncate text-[11px] text-[#6e6580]">
                        {r.description}
                      </div>
                    )}
                  </TableCell>
                  <TableCell>{statusBadge(r.status)}</TableCell>
                  <TableCell className="truncate font-mono text-[11px] text-[#4b4259]">
                    {r.hostname ? `${r.hostname} (${r.version || "v0"})` : "-"}
                  </TableCell>
                  <TableCell>
                    <div className="flex flex-wrap gap-1">
                      {r.capabilities.length > 0 ? (
                        r.capabilities.map((c) => (
                          <Badge
                            key={c}
                            variant="secondary"
                            className="rounded bg-[#eff6ff] px-1.5 py-0.5 font-mono text-[10px] font-normal text-[#1d4ed8]"
                          >
                            {c}
                          </Badge>
                        ))
                      ) : (
                        <span className="text-[#8b829c]">-</span>
                      )}
                    </div>
                  </TableCell>
                  <TableCell className="text-right text-[11px] text-[#6e6580]">
                    {r.last_seen_at
                      ? new Date(r.last_seen_at).toLocaleString(isZh ? "zh-CN" : "en-US", {
                          hour12: false,
                        })
                      : "-"}
                  </TableCell>
                  <TableCell className="text-right">
                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={() => void handleDelete(r.id)}
                      className="h-7 w-7 text-[#9c94ad] hover:bg-rose-50 hover:text-rose-600"
                      title={isZh ? "删除节点" : "Delete runner"}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Card>
      )}

      {/* 注册 Runner 弹窗 */}
      <Dialog open={showCreate} onOpenChange={setShowCreate}>
        <DialogContent className="max-w-md bg-white">
          <form onSubmit={handleCreate} className="space-y-4">
            <DialogHeader>
              <DialogTitle className="text-sm font-bold text-[#1d1729]">
                {isZh ? "注册新的 Target Runner" : "Register Target Runner"}
              </DialogTitle>
            </DialogHeader>

            <div className="space-y-1.5">
              <Label htmlFor="runner-name" className="text-xs font-semibold text-[#3e3446]">
                {isZh ? "节点名称" : "Runner Name"}
              </Label>
              <Input
                id="runner-name"
                type="text"
                required
                autoFocus
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder={isZh ? "例如：prod-vpc-shanghai" : "e.g. prod-vpc-us-east"}
                className="h-9 text-xs"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="runner-desc" className="text-xs font-semibold text-[#3e3446]">
                {isZh ? "环境说明（可选）" : "Description (optional)"}
              </Label>
              <Input
                id="runner-desc"
                type="text"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder={
                  isZh ? "例如：生产环境 K8s 集群内网探针" : "e.g. Production K8s cluster probe"
                }
                className="h-9 text-xs"
              />
            </div>

            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setShowCreate(false)}
              >
                {isZh ? "取消" : "Cancel"}
              </Button>
              <Button type="submit" size="sm" disabled={creating}>
                {creating
                  ? isZh
                    ? "创建中..."
                    : "Creating..."
                  : isZh
                    ? "生成部署命令"
                    : "Generate Token"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* 一次性 Token 与部署命令弹窗 */}
      <Dialog open={Boolean(createdToken)} onOpenChange={(open) => !open && setCreatedToken(null)}>
        <DialogContent className="max-w-xl bg-white">
          {createdToken && (
            <>
              <DialogHeader>
                <DialogTitle className="flex items-center gap-2 text-sm font-bold text-[#1d1729]">
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                  {isZh
                    ? `Runner「${createdToken.runner.name}」已创建`
                    : `Runner "${createdToken.runner.name}" Created`}
                </DialogTitle>
                <DialogDescription className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                  {isZh
                    ? "请立即复制下方 Token 或部署命令，关闭弹窗后将无法再次查看明文 Token。"
                    : "Copy this token or command now. For security, the plaintext token will not be shown again."}
                </DialogDescription>
              </DialogHeader>

              <div>
                <div className="mb-1 flex items-center justify-between text-xs font-semibold text-[#3e3446]">
                  <span className="inline-flex items-center gap-1">
                    <Terminal className="h-3.5 w-3.5 text-[#2563eb]" />
                    {isZh ? "方式一：Docker 一键部署（推荐）" : "Option 1: Docker Run (Recommended)"}
                  </span>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => void copyText("docker", dockerCmd)}
                    className="h-6 px-2 text-[11px] font-medium text-[#2563eb]"
                  >
                    <Copy className="h-3 w-3" />
                    {copiedKey === "docker" ? (isZh ? "已复制" : "Copied") : isZh ? "复制命令" : "Copy"}
                  </Button>
                </div>
                <pre className="overflow-x-auto rounded-md border border-[#e2dfec] bg-[#faf9fc] p-3 font-mono text-[11px] text-[#1d1729]">
                  {dockerCmd}
                </pre>
              </div>

              <div>
                <div className="mb-1 flex items-center justify-between text-xs font-semibold text-[#3e3446]">
                  <span>{isZh ? "方式二：Python CLI 启动" : "Option 2: Python CLI"}</span>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => void copyText("cli", cliCmd)}
                    className="h-6 px-2 text-[11px] font-medium text-[#2563eb]"
                  >
                    <Copy className="h-3 w-3" />
                    {copiedKey === "cli" ? (isZh ? "已复制" : "Copied") : isZh ? "复制命令" : "Copy"}
                  </Button>
                </div>
                <pre className="overflow-x-auto rounded-md border border-[#e2dfec] bg-[#faf9fc] p-3 font-mono text-[11px] text-[#1d1729]">
                  {cliCmd}
                </pre>
              </div>

              <DialogFooter>
                <Button type="button" size="sm" onClick={() => setCreatedToken(null)}>
                  {isZh ? "完成" : "Done"}
                </Button>
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
