"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  BookOpen,
  ChevronDown,
  ChevronRight,
  FileText,
  Folder,
  FolderOpen,
  RefreshCw,
  X,
} from "lucide-react";
import { useI18n } from "@/i18n/I18nProvider";
import type { KnowledgeNode, KnowledgeTreeResponse } from "@/types/knowledge";

interface KnowledgeMountPickerProps {
  value: string[];
  onChange: (mounts: string[]) => void;
  compact?: boolean;
  title?: string;
}

function isUnderFolder(path: string, folder: string): boolean {
  return path !== folder && path.startsWith(folder + "/");
}

function collectFolders(nodes: KnowledgeNode[], acc: string[] = []): string[] {
  for (const node of nodes) {
    if (node.kind === "folder") {
      acc.push(node.path);
      collectFolders(node.children, acc);
    }
  }
  return acc;
}

export function KnowledgeMountPicker({
  value,
  onChange,
  compact = false,
  title,
}: KnowledgeMountPickerProps) {
  const { locale } = useI18n();
  const isZh = locale === "zh";

  const [tree, setTree] = useState<KnowledgeNode[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [initialised, setInitialised] = useState(false);

  const loadTree = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const resp = await fetch("/api/knowledge/tree", { cache: "no-store" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = (await resp.json()) as KnowledgeTreeResponse;
      const nodes = data.tree || [];
      setTree(nodes);
      if (!initialised) {
        // 默认展开顶层文件夹
        setExpanded(new Set(nodes.filter((n) => n.kind === "folder").map((n) => n.path)));
        setInitialised(true);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [initialised]);

  useEffect(() => {
    void loadTree();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const kindByPath = useMemo(() => {
    const map = new Map<string, "folder" | "file">();
    const walk = (nodes: KnowledgeNode[]) => {
      for (const node of nodes) {
        map.set(node.path, node.kind);
        if (node.children?.length) walk(node.children);
      }
    };
    walk(tree);
    return map;
  }, [tree]);

  const folders = useMemo(() => collectFolders(tree), [tree]);

  const mountedFolders = useMemo(
    () => value.filter((path) => kindByPath.get(path) === "folder" || !path.toLowerCase().endsWith(".md")),
    [value, kindByPath],
  );

  const toggle = (path: string, kind: "folder" | "file") => {
    const exists = value.includes(path);
    if (exists) {
      onChange(value.filter((item) => item !== path));
      return;
    }
    let next = [...value];
    if (kind === "folder") {
      // 挂载整个文件夹时移除其下已被单独挂载的冗余条目
      next = next.filter((item) => !isUnderFolder(item, path));
    }
    next.push(path);
    onChange(next);
  };

  const removeChip = (path: string) => {
    onChange(value.filter((item) => item !== path));
  };

  const toggleExpanded = (path: string) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
  };

  const isCovered = (path: string) =>
    mountedFolders.some((folder) => isUnderFolder(path, folder)) && !value.includes(path);

  const renderNodes = (nodes: KnowledgeNode[], depth: number): React.ReactNode => {
    return nodes.map((node) => {
      const isFolder = node.kind === "folder";
      const checked = value.includes(node.path);
      const covered = isCovered(node.path);
      const open = expanded.has(node.path);
      const indent = compact ? 10 + depth * 12 : 12 + depth * 14;

      return (
        <div key={node.path}>
          <div
            className={`group flex items-center gap-1 rounded-md pr-1.5 hover:bg-slate-50 ${
              compact ? "py-[3px]" : "py-1"
            }`}
            style={{ paddingLeft: indent }}
          >
            {isFolder ? (
              <button
                type="button"
                onClick={() => toggleExpanded(node.path)}
                className="grid h-4 w-4 shrink-0 place-items-center rounded text-slate-400 hover:text-slate-700"
                aria-label={open ? "Collapse" : "Expand"}
              >
                {open ? (
                  <ChevronDown className="h-3.5 w-3.5" />
                ) : (
                  <ChevronRight className="h-3.5 w-3.5" />
                )}
              </button>
            ) : (
              <span className="h-4 w-4 shrink-0" />
            )}

            <label className="flex min-w-0 flex-1 cursor-pointer items-center gap-1.5">
              <input
                type="checkbox"
                checked={checked || covered}
                disabled={covered}
                onChange={() => toggle(node.path, node.kind)}
                className="h-3.5 w-3.5 shrink-0 rounded border-slate-300 accent-blue-600"
              />
              {isFolder ? (
                open ? (
                  <FolderOpen className="h-3.5 w-3.5 shrink-0 text-blue-600" />
                ) : (
                  <Folder className="h-3.5 w-3.5 shrink-0 text-blue-600" />
                )
              ) : (
                <FileText className="h-3.5 w-3.5 shrink-0 text-slate-400" />
              )}
              <span
                className={`truncate ${compact ? "text-[11.5px]" : "text-xs"} ${
                  isFolder ? "font-medium text-slate-700" : "text-slate-600"
                }`}
                title={node.path}
              >
                {isFolder ? node.name : node.name.replace(/\.md$/i, "")}
              </span>
              {!isFolder && node.ai_extracted && (
                <span className="shrink-0 rounded bg-blue-50 px-1 py-px text-[9px] font-semibold uppercase text-blue-600">
                  AI
                </span>
              )}
            </label>
          </div>

          {isFolder && open && node.children.length > 0 && renderNodes(node.children, depth + 1)}
        </div>
      );
    });
  };

  return (
    <div className="rounded-lg border border-slate-200 bg-white">
      <div
        className={`flex items-center justify-between gap-2 border-b border-slate-200 ${
          compact ? "px-2.5 py-1.5" : "px-3 py-2"
        }`}
      >
        <div className="flex min-w-0 items-center gap-1.5">
          <BookOpen className="h-3.5 w-3.5 shrink-0 text-blue-600" />
          <span className={`truncate font-semibold text-slate-800 ${compact ? "text-[11.5px]" : "text-xs"}`}>
            {title || (isZh ? "挂载知识（文件夹 / 笔记）" : "Mount knowledge (folders / notes)")}
          </span>
          {value.length > 0 && (
            <span className="shrink-0 rounded-full bg-blue-50 px-1.5 py-0.5 text-[10px] font-semibold text-blue-700">
              {isZh ? `已挂载 ${value.length} 项` : `${value.length} mounted`}
            </span>
          )}
        </div>
        <button
          type="button"
          onClick={() => void loadTree()}
          disabled={loading}
          className="grid h-5 w-5 shrink-0 place-items-center rounded text-slate-400 hover:bg-slate-100 hover:text-slate-700 disabled:opacity-50"
          title={isZh ? "刷新目录" : "Refresh tree"}
        >
          <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
        </button>
      </div>

      {/* 已选挂载 chips */}
      {value.length > 0 && (
        <div className={`flex flex-wrap gap-1 border-b border-slate-200 bg-slate-50/60 ${compact ? "px-2 py-1.5" : "px-3 py-2"}`}>
          {value.map((path) => {
            const isFolder = kindByPath.get(path) === "folder";
            return (
              <span
                key={path}
                className="inline-flex max-w-full items-center gap-1 rounded-full border border-blue-200 bg-blue-50 px-2 py-0.5 text-[10.5px] font-medium text-blue-700"
                title={path}
              >
                {isFolder ? (
                  <Folder className="h-3 w-3 shrink-0" />
                ) : (
                  <FileText className="h-3 w-3 shrink-0" />
                )}
                <span className="truncate">{path}</span>
                <button
                  type="button"
                  onClick={() => removeChip(path)}
                  className="grid h-3.5 w-3.5 shrink-0 place-items-center rounded-full text-blue-500 hover:bg-blue-100 hover:text-blue-800"
                  aria-label={`Remove ${path}`}
                >
                  <X className="h-2.5 w-2.5" />
                </button>
              </span>
            );
          })}
        </div>
      )}

      {error && (
        <div className={`text-[11px] text-rose-600 ${compact ? "px-2.5 py-1.5" : "px-3 py-2"}`}>
          {isZh ? "加载知识目录失败：" : "Failed to load knowledge tree: "}
          {error}
        </div>
      )}

      <div
        className={`overflow-y-auto py-1 ${
          compact ? "max-h-36" : "max-h-56"
        }`}
      >
        {!loading && tree.length === 0 && !error && (
          <div className={`text-[11px] text-slate-400 ${compact ? "px-2.5 py-3" : "px-3 py-4"}`}>
            {isZh
              ? "暂无知识文件夹或笔记，请先到「知识」页面创建。"
              : "No knowledge folders or notes yet. Create some in the Knowledge page first."}
          </div>
        )}
        {renderNodes(tree, 0)}
      </div>

      {!compact && folders.length > 0 && (
        <div className="border-t border-slate-200 px-3 py-1.5 text-[10.5px] text-slate-400">
          {isZh
            ? "勾选文件夹会递归挂载其中所有 .md 笔记；也可单独勾选具体笔记。"
            : "Checking a folder recursively mounts all .md notes inside; you can also pick individual notes."}
        </div>
      )}
    </div>
  );
}
