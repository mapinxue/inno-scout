"use client";

import {
  Fragment,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  BookOpen,
  Check,
  ChevronDown,
  ChevronRight,
  Eye,
  FilePlus2,
  FileText,
  Folder,
  FolderInput,
  FolderOpen,
  FolderPlus,
  Loader2,
  Pencil,
  RefreshCw,
  Save,
  Search,
  Sparkles,
  SplitSquareHorizontal,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { useI18n } from "@/i18n/I18nProvider";
import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import type {
  AiAnalysisStatus,
  KnowledgeNode,
  KnowledgeNote,
  KnowledgeTreeResponse,
} from "@/types/knowledge";

/* ------------------------------------------------------------------ */
/* Supported file types (must be convertible to Markdown)              */
/* ------------------------------------------------------------------ */

export const SUPPORTED_EXTENSIONS = [
  ".doc",
  ".docx",
  ".pdf",
  ".xlsx",
  ".xls",
  ".pptx",
  ".html",
  ".htm",
  ".md",
  ".txt",
  ".yaml",
  ".yml",
  ".json",
  ".csv",
  ".log",
  ".ini",
  ".conf",
] as const;

const SUPPORTED_ACCEPT = SUPPORTED_EXTENSIONS.join(",");

function fileExtension(name: string): string {
  const idx = name.lastIndexOf(".");
  return idx === -1 ? "" : name.slice(idx).toLowerCase();
}

function isSupportedFile(name: string): boolean {
  return (SUPPORTED_EXTENSIONS as readonly string[]).includes(fileExtension(name));
}

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}


/* ------------------------------------------------------------------ */
/* Markdown helpers (lightweight, no external deps)                     */
/* ------------------------------------------------------------------ */

const FRONTMATTER_RE =
  /^\ufeff?---[ \t]*\r?\n[\s\S]*?\r?\n(?:---|\.\.\.)[ \t]*(?:\r?\n|$)/;

export function stripFrontmatter(content: string): string {
  return (content || "").replace(FRONTMATTER_RE, "");
}

const INLINE_RE =
  /(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|(\*[^*\n]+\*)|(\[[^\]\n]+\]\([^)\n]+\))/g;

function renderInline(text: string, keyPrefix: string): React.ReactNode[] {
  const out: React.ReactNode[] = [];
  let last = 0;
  let idx = 0;
  INLINE_RE.lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = INLINE_RE.exec(text)) !== null) {
    if (match.index > last) out.push(text.slice(last, match.index));
    const token = match[0];
    const key = `${keyPrefix}-${idx++}`;
    if (token.startsWith("`")) {
      out.push(
        <code
          key={key}
          className="rounded bg-slate-100 px-1 py-0.5 font-mono text-[0.85em] text-slate-800"
        >
          {token.slice(1, -1)}
        </code>,
      );
    } else if (token.startsWith("**")) {
      out.push(
        <strong key={key} className="font-semibold text-slate-900">
          {token.slice(2, -2)}
        </strong>,
      );
    } else if (token.startsWith("*")) {
      out.push(<em key={key}>{token.slice(1, -1)}</em>);
    } else {
      const link = token.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
      if (link) {
        out.push(
          <a
            key={key}
            href={link[2]}
            target="_blank"
            rel="noreferrer"
            className="text-blue-600 hover:underline"
          >
            {link[1]}
          </a>,
        );
      } else {
        out.push(token);
      }
    }
    last = match.index + token.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

const isBlockStart = (line: string): boolean =>
  /^(#{1,6}\s|```|>|\s*[-*+]\s|\s*\d+\.\s|\||---+\s*$|\*\*\*+\s*$)/.test(line);

function MarkdownPreview({ content }: { content: string }) {
  const body = stripFrontmatter(content).replace(/\r\n/g, "\n");
  const lines = body.split("\n");
  const blocks: React.ReactNode[] = [];
  let i = 0;
  let key = 0;

  while (i < lines.length) {
    const line = lines[i];

    if (!line.trim()) {
      i += 1;
      continue;
    }

    // fenced code block
    if (line.trim().startsWith("```")) {
      const buf: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        buf.push(lines[i]);
        i += 1;
      }
      i += 1;
      blocks.push(
        <pre
          key={key++}
          className="my-3 overflow-x-auto rounded-lg border border-slate-200 bg-slate-50 p-3 font-mono text-[12px] leading-relaxed text-slate-800"
        >
          <code>{buf.join("\n")}</code>
        </pre>,
      );
      continue;
    }

    // heading
    const heading = line.match(/^(#{1,6})\s+(.*)$/);
    if (heading) {
      const level = heading[1].length;
      const cls =
        level === 1
          ? "mt-5 mb-3 border-b border-slate-200 pb-2 text-[22px] font-bold text-slate-900 first:mt-0"
          : level === 2
            ? "mt-5 mb-2 text-[18px] font-bold text-slate-900"
            : level === 3
              ? "mt-4 mb-2 text-[15px] font-semibold text-slate-900"
              : "mt-3 mb-1.5 text-[13px] font-semibold text-slate-800";
      blocks.push(
        <div key={key++} className={cls}>
          {renderInline(heading[2], `h${key}`)}
        </div>,
      );
      i += 1;
      continue;
    }

    // horizontal rule
    if (/^\s*([-*_])\s*(\1\s*){2,}$/.test(line)) {
      blocks.push(<Separator key={key++} className="my-4" />);
      i += 1;
      continue;
    }

    // table
    if (
      line.includes("|") &&
      i + 1 < lines.length &&
      /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])
    ) {
      const parseRow = (row: string) =>
        row
          .trim()
          .replace(/^\|/, "")
          .replace(/\|$/, "")
          .split("|")
          .map((cell) => cell.trim());
      const headers = parseRow(line);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].includes("|") && lines[i].trim() !== "") {
        rows.push(parseRow(lines[i]));
        i += 1;
      }
      blocks.push(
        <div key={key++} className="my-3 overflow-x-auto rounded-lg border border-slate-200">
          <table className="w-full border-collapse text-[12px]">
            <thead className="bg-slate-50 text-left text-slate-600">
              <tr>
                {headers.map((cell, ci) => (
                  <th
                    key={ci}
                    className="border-b border-slate-200 px-3 py-2 font-semibold"
                  >
                    {renderInline(cell, `th${key}-${ci}`)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, ri) => (
                <tr key={ri} className="border-b border-slate-100 last:border-b-0">
                  {headers.map((_, ci) => (
                    <td key={ci} className="px-3 py-1.5 align-top text-slate-700">
                      {renderInline(row[ci] ?? "", `td${key}-${ri}-${ci}`)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }

    // blockquote
    if (line.trim().startsWith(">")) {
      const buf: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith(">")) {
        buf.push(lines[i].trim().replace(/^>\s?/, ""));
        i += 1;
      }
      blocks.push(
        <blockquote
          key={key++}
          className="my-3 border-l-2 border-blue-500 bg-blue-50/40 px-3 py-2 text-[13px] leading-relaxed text-slate-600"
        >
          {buf.map((b, bi) => (
            <div key={bi}>{renderInline(b, `bq${key}-${bi}`)}</div>
          ))}
        </blockquote>,
      );
      continue;
    }

    // lists
    if (/^\s*([-*+]|\d+\.)\s+/.test(line)) {
      const ordered = /^\s*\d+\.\s+/.test(line);
      const items: string[] = [];
      while (i < lines.length && /^\s*([-*+]|\d+\.)\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*([-*+]|\d+\.)\s+/, ""));
        i += 1;
      }
      const listClass = `my-2 space-y-1 pl-5 text-[13px] leading-relaxed text-slate-700 ${
        ordered ? "list-decimal" : "list-disc"
      }`;
      blocks.push(
        ordered ? (
          <ol key={key++} className={listClass}>
            {items.map((item, ii) => (
              <li key={ii}>{renderInline(item, `li${key}-${ii}`)}</li>
            ))}
          </ol>
        ) : (
          <ul key={key++} className={listClass}>
            {items.map((item, ii) => (
              <li key={ii}>{renderInline(item, `li${key}-${ii}`)}</li>
            ))}
          </ul>
        ),
      );
      continue;
    }

    // paragraph
    const para: string[] = [line];
    i += 1;
    while (i < lines.length && lines[i].trim() && !isBlockStart(lines[i])) {
      para.push(lines[i]);
      i += 1;
    }
    blocks.push(
      <p key={key++} className="my-2 text-[13px] leading-relaxed text-slate-700">
        {para.map((part, pi) => (
          <Fragment key={pi}>
            {pi > 0 && <br />}
            {renderInline(part, `p${key}-${pi}`)}
          </Fragment>
        ))}
      </p>,
    );
  }

  if (blocks.length === 0) {
    return (
      <div className="px-4 py-6 text-[13px] text-slate-400">
        {"" /* empty preview; caller shows placeholder */}
      </div>
    );
  }

  return <div className="mx-auto w-full max-w-3xl px-6 py-5">{blocks}</div>;
}

/* ------------------------------------------------------------------ */
/* Shared helpers                                                       */
/* ------------------------------------------------------------------ */

function readFileAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("读取文件失败"));
    reader.readAsDataURL(file);
  });
}

function normalizeFolderPath(raw: string): string {
  return raw.trim().replace(/^\/+|\/+$/g, "");
}

function normalizeNotePath(raw: string): string {
  const cleaned = raw.trim().replace(/^\/+/, "");
  if (!cleaned) return "";
  return cleaned.toLowerCase().endsWith(".md") ? cleaned : `${cleaned}.md`;
}

function parentFolder(path: string): string {
  const idx = path.lastIndexOf("/");
  return idx === -1 ? "" : path.slice(0, idx);
}

function folderOfPath(path: string): string {
  return parentFolder(path);
}

function formatTime(iso: string | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString();
}

function collectFolderPaths(nodes: KnowledgeNode[], acc: string[] = []): string[] {
  for (const node of nodes) {
    if (node.kind === "folder") {
      acc.push(node.path);
      collectFolderPaths(node.children, acc);
    }
  }
  return acc;
}

function defaultExpandedPaths(data: KnowledgeTreeResponse | null | undefined): Set<string> {
  return new Set(
    (data?.tree || [])
      .filter((node) => node.kind === "folder")
      .map((node) => node.path),
  );
}

function filterTree(nodes: KnowledgeNode[], query: string): KnowledgeNode[] {
  if (!query.trim()) return nodes;
  const q = query.trim().toLowerCase();
  const result: KnowledgeNode[] = [];
  for (const node of nodes) {
    const selfMatch =
      node.name.toLowerCase().includes(q) ||
      node.path.toLowerCase().includes(q) ||
      node.title.toLowerCase().includes(q) ||
      node.summary.toLowerCase().includes(q) ||
      node.tags.some((tag) => tag.toLowerCase().includes(q));
    const children = node.kind === "folder" ? filterTree(node.children, query) : [];
    if (selfMatch || children.length > 0) {
      result.push({ ...node, children });
    }
  }
  return result;
}

/* ------------------------------------------------------------------ */
/* Generic prompt dialog                                                */
/* ------------------------------------------------------------------ */

interface PromptDialogProps {
  title: string;
  label?: string;
  initialValue?: string;
  placeholder?: string;
  confirmLabel: string;
  cancelLabel: string;
  multiline?: boolean;
  allowEmpty?: boolean;
  busy?: boolean;
  onCancel: () => void;
  onConfirm: (value: string) => void;
}

function PromptDialog({
  title,
  label,
  initialValue = "",
  placeholder,
  confirmLabel,
  cancelLabel,
  multiline = false,
  allowEmpty = false,
  busy = false,
  onCancel,
  onConfirm,
}: PromptDialogProps) {
  const [value, setValue] = useState(initialValue);
  const disabled = busy || (!allowEmpty && !value.trim());

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !busy) onCancel();
      }}
    >
      <DialogContent className="max-w-md gap-3 p-5" aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle className="text-sm font-bold text-slate-900">{title}</DialogTitle>
          <DialogDescription className="sr-only">{title}</DialogDescription>
        </DialogHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!disabled) onConfirm(value);
          }}
          className="space-y-3"
        >
          {label && (
            <Label
              htmlFor="knowledge-prompt-input"
              className="block text-[11.5px] font-medium text-slate-600"
            >
              {label}
            </Label>
          )}
          {multiline ? (
            <Textarea
              id="knowledge-prompt-input"
              autoFocus
              rows={3}
              value={value}
              onChange={(e) => setValue(e.target.value)}
              placeholder={placeholder}
              className="min-h-[72px] text-xs text-slate-800"
            />
          ) : (
            <Input
              id="knowledge-prompt-input"
              autoFocus
              value={value}
              onChange={(e) => setValue(e.target.value)}
              placeholder={placeholder}
              className="h-8 font-mono text-xs text-slate-800"
            />
          )}
          <DialogFooter className="mt-1">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={onCancel}
              disabled={busy}
              className="h-8 text-xs"
            >
              {cancelLabel}
            </Button>
            <Button type="submit" size="sm" disabled={disabled} className="h-8 text-xs font-semibold">
              {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {confirmLabel}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/* ------------------------------------------------------------------ */
/* Move file dialog                                                     */
/* ------------------------------------------------------------------ */

interface MoveDialogProps {
  sourcePath: string;
  folders: string[];
  isZh: boolean;
  busy: boolean;
  onCancel: () => void;
  onConfirm: (targetFolder: string, newName: string) => void;
}

function MoveDialog({
  sourcePath,
  folders,
  isZh,
  busy,
  onCancel,
  onConfirm,
}: MoveDialogProps) {
  const currentFolder = parentFolder(sourcePath);
  const currentName = sourcePath.split("/").pop() || sourcePath;
  const initialSelect =
    currentFolder && folders.includes(currentFolder) ? currentFolder : currentFolder ? "__custom__" : "__root__";

  const [folderSelect, setFolderSelect] = useState(initialSelect);
  const [customFolder, setCustomFolder] = useState(
    initialSelect === "__custom__" ? currentFolder : "",
  );
  const [newName, setNewName] = useState(currentName);

  const targetFolder = normalizeFolderPath(
    folderSelect === "__root__"
      ? ""
      : folderSelect === "__custom__"
        ? customFolder
        : folderSelect,
  );
  const trimmedName = newName.trim();
  const unchanged =
    targetFolder === currentFolder && (!trimmedName || trimmedName === currentName);
  const disabled = busy || unchanged;

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !busy) onCancel();
      }}
    >
      <DialogContent className="max-w-md gap-3 p-5" aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle className="text-sm font-bold text-slate-900">
            {isZh ? "移动文件" : "Move File"}
          </DialogTitle>
          <DialogDescription className="text-[11px] text-slate-500">
            {isZh ? `当前路径：${sourcePath}` : `Current path: ${sourcePath}`}
          </DialogDescription>
        </DialogHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!disabled) onConfirm(targetFolder, trimmedName);
          }}
          className="space-y-3"
        >
          <div>
            <Label
              htmlFor="move-target-folder"
              className="mb-1 block text-[11.5px] font-medium text-slate-600"
            >
              {isZh ? "目标文件夹" : "Target folder"}
            </Label>
            <Select value={folderSelect} onValueChange={setFolderSelect}>
              <SelectTrigger id="move-target-folder" className="h-8 text-xs text-slate-800">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="__root__" className="text-xs">
                  {isZh ? "根目录 /" : "Root /"}
                </SelectItem>
                {folders.map((folder) => (
                  <SelectItem key={folder} value={folder} className="text-xs">
                    {folder}
                  </SelectItem>
                ))}
                <SelectItem value="__custom__" className="text-xs">
                  {isZh ? "自定义路径…" : "Custom path…"}
                </SelectItem>
              </SelectContent>
            </Select>
          </div>

          {folderSelect === "__custom__" && (
            <div>
              <Label
                htmlFor="move-custom-folder"
                className="mb-1 block text-[11.5px] font-medium text-slate-600"
              >
                {isZh ? "新文件夹路径（不存在会自动创建）" : "New folder path (created automatically)"}
              </Label>
              <Input
                id="move-custom-folder"
                value={customFolder}
                onChange={(e) => setCustomFolder(e.target.value)}
                placeholder={isZh ? "例如 ops/servers" : "e.g. ops/servers"}
                className="h-8 font-mono text-xs text-slate-800"
              />
            </div>
          )}

          <div>
            <Label
              htmlFor="move-new-name"
              className="mb-1 block text-[11.5px] font-medium text-slate-600"
            >
              {isZh ? "新文件名（可选，自动加 .md）" : "New filename (optional, .md added)"}
            </Label>
            <Input
              id="move-new-name"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder={currentName}
              className="h-8 font-mono text-xs text-slate-800"
            />
          </div>

          <DialogFooter className="mt-1">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={onCancel}
              disabled={busy}
              className="h-8 text-xs"
            >
              {isZh ? "取消" : "Cancel"}
            </Button>
            <Button type="submit" size="sm" disabled={disabled} className="h-8 text-xs font-semibold">
              {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {isZh ? "移动" : "Move"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/* ------------------------------------------------------------------ */
/* Upload & AI Extract modal                                            */
/* ------------------------------------------------------------------ */

interface ExtractFileItem {
  file: File;
  /** Relative path for folder uploads; plain filename for file uploads. */
  relativePath: string;
}

interface ExtractModalProps {
  folders: string[];
  initialFolder: string;
  onClose: () => void;
  onNoteUploaded: (note: KnowledgeNote, isFirst: boolean) => void;
}

function ExtractModal({ folders, initialFolder, onClose, onNoteUploaded }: ExtractModalProps) {
  const { locale } = useI18n();
  const isZh = locale === "zh";

  const [tab, setTab] = useState<"files" | "folder" | "text">("files");
  const [fileItems, setFileItems] = useState<ExtractFileItem[]>([]);
  const [folderItems, setFolderItems] = useState<ExtractFileItem[]>([]);
  const [dragOver, setDragOver] = useState(false);
  const [rawText, setRawText] = useState("");
  const [textFilename, setTextFilename] = useState("");
  const [folderSelect, setFolderSelect] = useState(
    initialFolder && folders.includes(initialFolder) ? initialFolder : initialFolder ? "__custom__" : "__root__",
  );
  const [customFolder, setCustomFolder] = useState(
    initialFolder && !folders.includes(initialFolder) ? initialFolder : "",
  );
  const [targetName, setTargetName] = useState("");
  const [hint, setHint] = useState("");
  const [useAi, setUseAi] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [progress, setProgress] = useState<{ done: number; total: number; current: string } | null>(
    null,
  );

  const activeItems = tab === "files" ? fileItems : tab === "folder" ? folderItems : [];
  const validItems = useMemo(
    () => activeItems.filter((item) => isSupportedFile(item.file.name)),
    [activeItems],
  );
  const invalidItems = useMemo(
    () => activeItems.filter((item) => !isSupportedFile(item.file.name)),
    [activeItems],
  );

  const baseFolder = normalizeFolderPath(
    folderSelect === "__root__"
      ? ""
      : folderSelect === "__custom__"
        ? customFolder
        : folderSelect,
  );

  const canSubmit =
    !busy &&
    (tab === "text" ? Boolean(rawText.trim()) : validItems.length > 0);

  async function handleSubmit() {
    if (!canSubmit) {
      setError(
        tab === "text"
          ? isZh
            ? "请先粘贴原始文本"
            : "Paste raw text first"
          : isZh
            ? "没有可转换的文件，请先选择受支持格式的文件"
            : "No convertible files selected — choose supported formats first",
      );
      return;
    }
    setBusy(true);
    setError(null);
    setProgress(null);
    try {
      if (tab === "text") {
        const body: Record<string, unknown> = {
          filename: textFilename.trim() || "pasted-text.md",
          folder: baseFolder,
          hint: hint.trim(),
          use_ai: useAi,
          target_name: targetName.trim(),
          raw_text: rawText,
        };
        const resp = await fetch("/api/knowledge/extract", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
        onNoteUploaded(data.note as KnowledgeNote, true);
        onClose();
        return;
      }

      const total = validItems.length;
      const failures: string[] = [];
      let successCount = 0;
      const singleFile = total === 1;
      for (let i = 0; i < total; i += 1) {
        const item = validItems[i];
        setProgress({ done: i, total, current: item.relativePath });
        try {
          const dataUrl = await readFileAsDataUrl(item.file);
          // For folder uploads, keep the relative subfolder structure under the target folder.
          const relDir =
            tab === "folder" && item.relativePath.includes("/")
              ? item.relativePath.slice(0, item.relativePath.lastIndexOf("/"))
              : "";
          const itemFolder = normalizeFolderPath(
            [baseFolder, relDir].filter(Boolean).join("/"),
          );
          const body: Record<string, unknown> = {
            filename: item.file.name,
            content_base64: dataUrl.includes(",") ? dataUrl.split(",")[1] : dataUrl,
            folder: itemFolder,
            hint: hint.trim(),
            use_ai: useAi,
            target_name: singleFile ? targetName.trim() : "",
          };
          const resp = await fetch("/api/knowledge/extract", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          });
          const data = await resp.json().catch(() => ({}));
          if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
          successCount += 1;
          onNoteUploaded(data.note as KnowledgeNote, successCount === 1);
        } catch (err) {
          failures.push(
            `${item.relativePath}: ${err instanceof Error ? err.message : String(err)}`,
          );
        }
        setProgress({ done: i + 1, total, current: item.relativePath });
      }

      if (successCount > 0 && failures.length === 0) {
        onClose();
        return;
      }
      if (successCount > 0) {
        setError(
          isZh
            ? `已完成 ${successCount} / ${total}，失败 ${failures.length} 个：${failures.slice(0, 3).join("；")}`
            : `${successCount} / ${total} completed, ${failures.length} failed: ${failures.slice(0, 3).join("; ")}`,
        );
      } else {
        setError(
          isZh
            ? `全部提取失败：${failures.slice(0, 3).join("；")}`
            : `All extractions failed: ${failures.slice(0, 3).join("; ")}`,
        );
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  const renderSelection = () => {
    if (activeItems.length === 0) return null;
    return (
      <div className="mt-2 max-h-52 w-full min-w-0 space-y-1.5 overflow-x-hidden overflow-y-auto rounded-md border border-slate-200 bg-white p-2">
        {validItems.length > 0 && (
          <div className="min-w-0">
            <div className="mb-1 flex items-center gap-1 text-[11px] font-semibold text-emerald-700">
              <Check className="h-3 w-3 shrink-0" />
              {isZh
                ? `可转换文件（${validItems.length} 个）`
                : `Convertible files (${validItems.length})`}
            </div>
            <ul className="min-w-0 space-y-0.5">
              {validItems.map((item) => (
                <li
                  key={item.relativePath}
                  className="flex min-w-0 items-center gap-1.5 rounded px-1 py-0.5 text-[11px] text-slate-700"
                >
                  <FileText className="h-3 w-3 shrink-0 text-slate-400" />
                  <span
                    className="block min-w-0 flex-1 truncate font-mono"
                    title={item.relativePath}
                  >
                    {item.relativePath}
                  </span>
                  <span className="shrink-0 text-[10px] text-slate-400">
                    {formatBytes(item.file.size)}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
        {invalidItems.length > 0 && (
          <div className="min-w-0">
            <div className="mb-1 flex items-center gap-1 text-[11px] font-semibold text-rose-700">
              <X className="h-3 w-3 shrink-0" />
              {isZh
                ? `不支持格式已拦截（${invalidItems.length} 个，原因：无法转为 Markdown）`
                : `Unsupported files blocked (${invalidItems.length}, reason: cannot convert to Markdown)`}
            </div>
            <ul className="min-w-0 space-y-0.5">
              {invalidItems.map((item) => (
                <li
                  key={item.relativePath}
                  className="flex min-w-0 items-center gap-1.5 rounded bg-rose-50/60 px-1 py-0.5 text-[11px] text-rose-600"
                >
                  <X className="h-3 w-3 shrink-0" />
                  <span
                    className="block min-w-0 flex-1 truncate font-mono line-through"
                    title={item.relativePath}
                  >
                    {item.relativePath}
                  </span>
                  <span className="shrink-0 text-[10px]">{fileExtension(item.file.name) || "no ext"}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    );
  };

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !busy) onClose();
      }}
    >
      <DialogContent className="max-h-[90vh] w-[calc(100vw-2rem)] max-w-xl gap-3 overflow-x-hidden overflow-y-auto p-5">
        <DialogHeader>
          <div className="flex items-center gap-2">
            <div className="grid h-7 w-7 place-items-center rounded-lg bg-blue-50 text-blue-600">
              <Upload className="h-4 w-4" />
            </div>
            <div className="min-w-0">
              <DialogTitle className="text-sm font-bold text-slate-900">
                {isZh ? "上传提取为 Markdown 笔记" : "Upload & Extract to Markdown Note"}
              </DialogTitle>
              <DialogDescription className="text-[11px] text-slate-500">
                {isZh
                  ? "支持 .doc / .docx / .pdf / .xlsx / .xls / .pptx / .html / .md / .txt / .yaml / .json / .csv / .log / .ini / .conf（MarkItDown 高保真转换为 Markdown）。"
                  : "Supports .doc / .docx / .pdf / .xlsx / .xls / .pptx / .html / .md / .txt / .yaml / .json / .csv / .log / .ini / .conf (MarkItDown high-fidelity Markdown conversion)."}
              </DialogDescription>
            </div>
          </div>
        </DialogHeader>

        <Tabs
          value={tab}
          onValueChange={(v) => {
            if (busy) return;
            setTab(v as "files" | "folder" | "text");
            setError(null);
          }}
          className="min-w-0 w-full"
        >
          <TabsList className="mb-3 h-8 p-0.5">
            <TabsTrigger value="files" className="h-7 px-3 text-xs" disabled={busy}>
              {isZh ? "上传文件（支持多选）" : "Upload files (multi-select)"}
            </TabsTrigger>
            <TabsTrigger value="folder" className="h-7 px-3 text-xs" disabled={busy}>
              {isZh ? "上传文件夹（批量）" : "Upload folder (batch)"}
            </TabsTrigger>
            <TabsTrigger value="text" className="h-7 px-3 text-xs" disabled={busy}>
              {isZh ? "粘贴文本" : "Paste text"}
            </TabsTrigger>
          </TabsList>

          <TabsContent value="files" className="mt-0 min-w-0">
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setDragOver(true);
              }}
              onDragLeave={() => setDragOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragOver(false);
                const dropped = Array.from(e.dataTransfer.files || []);
                if (dropped.length > 0) {
                  setFileItems(dropped.map((f) => ({ file: f, relativePath: f.name })));
                }
              }}
              className={cn(
                "rounded-lg border-2 border-dashed px-4 py-5 text-center transition",
                dragOver
                  ? "border-blue-500 bg-blue-50"
                  : "border-slate-200 bg-slate-50/60 hover:border-blue-300",
              )}
            >
              <Upload className="mx-auto mb-2 h-6 w-6 text-blue-500" />
              <div className="text-xs font-medium text-slate-700">
                {fileItems.length > 0
                  ? isZh
                    ? `已选择 ${fileItems.length} 个文件`
                    : `${fileItems.length} file(s) selected`
                  : isZh
                    ? "拖拽一个或多个文件到此处，或点击下方选择文件"
                    : "Drop one or more files here, or choose files below"}
              </div>
              <Input
                type="file"
                multiple
                accept={SUPPORTED_ACCEPT}
                disabled={busy}
                onChange={(e) =>
                  setFileItems(
                    Array.from(e.target.files || []).map((f) => ({
                      file: f,
                      relativePath: f.name,
                    })),
                  )
                }
                className="mt-2 h-8 w-full max-w-full cursor-pointer overflow-hidden text-ellipsis border-0 bg-transparent p-0 text-[11px] text-slate-500 shadow-none file:mr-2 file:rounded-md file:border-0 file:bg-blue-50 file:px-2.5 file:py-1 file:text-[11px] file:font-medium file:text-blue-700 hover:file:bg-blue-100"
              />
            </div>
            {renderSelection()}
          </TabsContent>

          <TabsContent value="folder" className="mt-0 min-w-0">
            <div className="rounded-lg border-2 border-dashed border-slate-200 bg-slate-50/60 px-4 py-5 text-center">
              <FolderOpen className="mx-auto mb-2 h-6 w-6 text-blue-500" />
              <div className="text-xs font-medium text-slate-700">
                {folderItems.length > 0
                  ? isZh
                    ? `已选择 ${folderItems.length} 个文件`
                    : `${folderItems.length} file(s) selected`
                  : isZh
                    ? "选择本地文件夹，自动保留子文件夹结构批量上传"
                    : "Choose a local folder — subfolder structure is preserved"}
              </div>
              <input
                type="file"
                multiple
                disabled={busy}
                {...({ webkitdirectory: "", directory: "" } as Record<string, string>)}
                onChange={(e) => {
                  const list = Array.from(e.target.files || []);
                  setFolderItems(
                    list.map((f) => ({
                      file: f,
                      relativePath:
                        (f as File & { webkitRelativePath?: string }).webkitRelativePath ||
                        f.name,
                    })),
                  );
                }}
                className="mt-2 block w-full max-w-full cursor-pointer overflow-hidden text-ellipsis text-[11px] text-slate-500 file:mr-2 file:rounded-md file:border-0 file:bg-blue-50 file:px-2.5 file:py-1 file:text-[11px] file:font-medium file:text-blue-700 hover:file:bg-blue-100"
              />
            </div>
            {renderSelection()}
          </TabsContent>

          <TabsContent value="text" className="mt-0 space-y-2">
            <div>
              <Label
                htmlFor="extract-source-filename"
                className="mb-1 block text-[11.5px] font-medium text-slate-600"
              >
                {isZh ? "原始文件名（可选，用于记录来源）" : "Source filename (optional)"}
              </Label>
              <Input
                id="extract-source-filename"
                value={textFilename}
                onChange={(e) => setTextFilename(e.target.value)}
                placeholder="notes.txt"
                className="h-8 text-xs text-slate-800"
              />
            </div>
            <div>
              <Label
                htmlFor="extract-raw-text"
                className="mb-1 block text-[11.5px] font-medium text-slate-600"
              >
                {isZh ? "粘贴原始文本 / YAML / JSON / Markdown" : "Paste raw text / YAML / JSON / Markdown"}
              </Label>
              <Textarea
                id="extract-raw-text"
                rows={6}
                value={rawText}
                onChange={(e) => setRawText(e.target.value)}
                placeholder={isZh ? "在此粘贴服务器清单、合同条款、运维红线等原始内容…" : "Paste server inventory, contract clauses, ops guardrails…"}
                className="min-h-[120px] font-mono text-xs text-slate-800"
              />
            </div>
          </TabsContent>
        </Tabs>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <Label
              htmlFor="extract-target-folder"
              className="mb-1 block text-[11.5px] font-medium text-slate-600"
            >
              {isZh ? "目标文件夹" : "Target folder"}
            </Label>
            <Select
              value={folderSelect || "__root__"}
              onValueChange={(v) => setFolderSelect(v === "__root__" ? "" : v)}
            >
              <SelectTrigger id="extract-target-folder" className="h-8 text-xs text-slate-800">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="__root__" className="text-xs">
                  {isZh ? "根目录" : "Root"}
                </SelectItem>
                {folders.map((folder) => (
                  <SelectItem key={folder} value={folder} className="text-xs">
                    {folder}
                  </SelectItem>
                ))}
                <SelectItem value="__custom__" className="text-xs">
                  {isZh ? "自定义路径…" : "Custom path…"}
                </SelectItem>
              </SelectContent>
            </Select>
          </div>
          {(tab !== "folder" && validItems.length <= 1) && (
            <div>
              <Label
                htmlFor="extract-target-name"
                className="mb-1 block text-[11.5px] font-medium text-slate-600"
              >
                {isZh ? "目标文件名（可选，自动加 .md）" : "Target filename (optional)"}
              </Label>
              <Input
                id="extract-target-name"
                value={targetName}
                onChange={(e) => setTargetName(e.target.value)}
                placeholder={isZh ? "例如 server-inventory" : "e.g. server-inventory"}
                className="h-8 font-mono text-xs text-slate-800"
              />
            </div>
          )}
        </div>

        {folderSelect === "__custom__" && (
          <div>
            <Label
              htmlFor="extract-custom-folder"
              className="mb-1 block text-[11.5px] font-medium text-slate-600"
            >
              {isZh ? "新文件夹路径（不存在会自动创建）" : "New folder path (created automatically)"}
            </Label>
            <Input
              id="extract-custom-folder"
              value={customFolder}
              onChange={(e) => setCustomFolder(e.target.value)}
              placeholder={isZh ? "例如 ops/servers 或 contracts/templates" : "e.g. ops/servers or contracts/templates"}
              className="h-8 font-mono text-xs text-slate-800"
            />
          </div>
        )}

        <div>
          <Label
            htmlFor="extract-hint"
            className="mb-1 block text-[11.5px] font-medium text-slate-600"
          >
            {isZh ? "提取提示（可选）" : "Extraction hint (optional)"}
          </Label>
          <Textarea
            id="extract-hint"
            rows={2}
            value={hint}
            onChange={(e) => setHint(e.target.value)}
            placeholder={
              isZh
                ? "例如：提取服务器 IP、端口与运维红线；或：提取合同模板与违约金条款"
                : "e.g. Extract server IPs, ports & ops guardrails; or contract templates & penalty clauses"
            }
            className="min-h-[56px] text-xs text-slate-800"
          />
        </div>

        <div className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50/60 px-3 py-2">
          <Label
            htmlFor="extract-use-ai"
            className="flex min-w-0 cursor-pointer items-center gap-2 text-xs font-normal text-slate-700"
          >
            <Sparkles className="h-3.5 w-3.5 shrink-0 text-blue-600" />
            <span>
              {isZh
                ? "使用 AI 提炼分析（在后台运行，不阻塞预览）"
                : "Run AI analysis in the background (non-blocking preview)"}
            </span>
          </Label>
          <Switch
            id="extract-use-ai"
            checked={useAi}
            onCheckedChange={setUseAi}
            className="shrink-0"
          />
        </div>

        {progress && (
          <div className="min-w-0 space-y-1">
            <div className="flex min-w-0 items-center justify-between gap-2 text-[11px] text-slate-600">
              <span className="shrink-0">
                {isZh
                  ? `已完成 ${progress.done} / ${progress.total}`
                  : `Completed ${progress.done} / ${progress.total}`}
              </span>
              <span
                className="block min-w-0 flex-1 truncate text-right font-mono text-[10px] text-slate-400"
                title={progress.current}
              >
                {progress.current}
              </span>
            </div>
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
              <div
                className="h-full rounded-full bg-blue-500 transition-all"
                style={{
                  width: `${progress.total ? Math.round((progress.done / progress.total) * 100) : 0}%`,
                }}
              />
            </div>
          </div>
        )}

        {error && (
          <div className="break-all rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-[11.5px] text-rose-700">
            {error}
          </div>
        )}

        <DialogFooter>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onClose}
            disabled={busy}
            className="h-8 text-xs"
          >
            {isZh ? "取消" : "Cancel"}
          </Button>
          <Button
            type="button"
            size="sm"
            onClick={() => void handleSubmit()}
            disabled={!canSubmit}
            className="h-8 text-xs font-semibold"
          >
            {busy ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Sparkles className="h-3.5 w-3.5" />
            )}
            {busy
              ? isZh
                ? "正在提取…"
                : "Extracting…"
              : tab === "text"
                ? isZh
                  ? "提取并生成笔记"
                  : "Extract & Create Note"
                : isZh
                  ? `开始提取（${validItems.length} 个）`
                  : `Upload & Extract (${validItems.length})`}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/* ------------------------------------------------------------------ */
/* Main view                                                            */
/* ------------------------------------------------------------------ */

type DialogState =
  | { kind: "new-folder"; parent: string }
  | { kind: "new-note"; parent: string }
  | { kind: "rename-folder"; path: string }
  | { kind: "move"; path: string }
  | { kind: "ai-reanalyze" };

type ViewMode = "edit" | "split" | "preview";

export interface KnowledgeViewProps {
  initialTree?: KnowledgeTreeResponse | null;
}

export function KnowledgeView({ initialTree }: KnowledgeViewProps = {}) {
  const { locale } = useI18n();
  const isZh = locale === "zh";

  const [treeData, setTreeData] = useState<KnowledgeTreeResponse | null>(
    initialTree ?? null,
  );
  const [treeLoading, setTreeLoading] = useState(false);
  const [expanded, setExpanded] = useState<Set<string>>(() =>
    defaultExpandedPaths(initialTree),
  );
  const [searchQuery, setSearchQuery] = useState("");

  const [note, setNote] = useState<KnowledgeNote | null>(null);
  const [selectedPath, setSelectedPath] = useState<string | null>(null);
  const [editorContent, setEditorContent] = useState("");
  const [baseline, setBaseline] = useState("");
  const [loadingNote, setLoadingNote] = useState(false);

  const [viewMode, setViewMode] = useState<ViewMode>("preview");
  const [renaming, setRenaming] = useState(false);
  const [renameValue, setRenameValue] = useState("");
  const [saving, setSaving] = useState(false);
  const [dialogBusy, setDialogBusy] = useState(false);
  const [dialog, setDialog] = useState<DialogState | null>(null);
  const [showExtract, setShowExtract] = useState(false);

  // AI analysis panel state
  const [aiPanelOpen, setAiPanelOpen] = useState(false);
  const [aiPanelNotePath, setAiPanelNotePath] = useState<string | null>(null);
  const [aiDraft, setAiDraft] = useState("");
  const [aiDraftOriginal, setAiDraftOriginal] = useState("");
  const [aiPanelMode, setAiPanelMode] = useState<"edit" | "preview">("preview");
  const [aiSaving, setAiSaving] = useState(false);
  const [aiTriggering, setAiTriggering] = useState(false);

  // Tree drag-and-drop state
  const [dragNotePath, setDragNotePath] = useState<string | null>(null);
  const [dragOverFolder, setDragOverFolder] = useState<string | null>(null);

  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const initialisedRef = useRef(Boolean(initialTree));
  const dirty = editorContent !== baseline;
  const aiDraftDirty = aiDraft !== aiDraftOriginal;
  const aiDraftDirtyRef = useRef(false);
  aiDraftDirtyRef.current = aiDraftDirty;
  const aiPanelNotePathRef = useRef<string | null>(null);
  aiPanelNotePathRef.current = aiPanelNotePath;

  const expandPaths = useCallback((paths: string[]) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      for (const path of paths) {
        const parts = path.split("/").filter(Boolean);
        let acc = "";
        for (const part of parts) {
          acc = acc ? `${acc}/${part}` : part;
          next.add(acc);
        }
      }
      return next;
    });
  }, []);

  const refreshTree = useCallback(async (): Promise<KnowledgeTreeResponse | null> => {
    setTreeLoading(true);
    try {
      const resp = await fetch("/api/knowledge/tree", { cache: "no-store" });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
      const parsed = data as KnowledgeTreeResponse;
      setTreeData(parsed);
      if (!initialisedRef.current) {
        initialisedRef.current = true;
        setExpanded(defaultExpandedPaths(parsed));
      }
      return parsed;
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      return null;
    } finally {
      setTreeLoading(false);
    }
  }, []);

  // 首次加载 + 后台轮询（只刷新目录树，绝不触碰编辑器内容）
  useEffect(() => {
    void refreshTree();
    const timer = setInterval(() => {
      if (typeof document !== "undefined" && document.hidden) return;
      void refreshTree();
    }, 20000);
    return () => clearInterval(timer);
  }, [refreshTree]);

  const applyLoadedNote = useCallback(
    (next: KnowledgeNote, options?: { force?: boolean }): boolean => {
      const hasUnsavedOther = Boolean(note && dirty && note.path !== next.path);
      if (hasUnsavedOther && !options?.force) {
        const ok = window.confirm(
          isZh
            ? "当前笔记有未保存的修改，切换后会丢失。是否继续？"
            : "The current note has unsaved changes that will be lost. Continue?",
        );
        if (!ok) return false;
      }
      setNote(next);
      setSelectedPath(next.path);
      setEditorContent(next.content);
      setBaseline(next.content);
      setRenaming(false);
      setNotice(null);
      // Reset AI analysis panel state for the newly opened note.
      setAiPanelOpen(false);
      setAiPanelNotePath(next.path);
      setAiDraft(next.ai_analysis || "");
      setAiDraftOriginal(next.ai_analysis || "");
      setAiPanelMode("edit");
      return true;
    },
    [note, dirty, isZh],
  );

  const openNote = useCallback(
    async (path: string) => {
      if (note && note.path === path) return;
      setLoadingNote(true);
      setError(null);
      try {
        const resp = await fetch(`/api/knowledge/notes?path=${encodeURIComponent(path)}`, {
          cache: "no-store",
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
        const loaded = data.note as KnowledgeNote;
        const switched = applyLoadedNote(loaded);
        if (switched) expandPaths([folderOfPath(loaded.path)]);
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err));
      } finally {
        setLoadingNote(false);
      }
    },
    [note, applyLoadedNote, expandPaths],
  );

  const saveNote = useCallback(
    async (options?: { newPath?: string; silent?: boolean }): Promise<KnowledgeNote | null> => {
      if (!note) return null;
      setSaving(true);
      setError(null);
      try {
        const resp = await fetch("/api/knowledge/notes", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            path: note.path,
            content: editorContent,
            new_path: options?.newPath ?? null,
          }),
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
        const saved = data.note as KnowledgeNote;
        setNote(saved);
        setSelectedPath(saved.path);
        setBaseline(contentBaseline(saved.content, editorContent));
        setRenaming(false);
        if (!options?.silent) {
          setNotice(isZh ? "已保存" : "Saved");
        } else if (options?.newPath) {
          setNotice(isZh ? `已重命名为 ${saved.path}` : `Renamed to ${saved.path}`);
        }
        void refreshTree();
        return saved;
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err));
        return null;
      } finally {
        setSaving(false);
      }
    },
    [note, editorContent, isZh, refreshTree],
  );

  // Cmd/Ctrl+S 保存
  const saveRef = useRef<() => void>(() => {});
  const noteOpenRef = useRef(false);
  saveRef.current = () => {
    if (note && !saving) void saveNote();
  };
  noteOpenRef.current = Boolean(note);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "s") {
        if (!noteOpenRef.current) return;
        event.preventDefault();
        saveRef.current();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  // Poll AI analysis status while running; only touch ai_* fields, never the editor or draft.
  const aiStatus: AiAnalysisStatus =
    note?.ai_status ?? (note?.ai_analysis ? "ready" : "idle");
  const aiRunning = aiStatus === "pending" || aiStatus === "running";
  const notePathForPoll = note?.path;
  useEffect(() => {
    if (!notePathForPoll || (aiStatus !== "pending" && aiStatus !== "running")) return;
    const path = notePathForPoll;
    let cancelled = false;
    let finished = false;
    const poll = async () => {
      if (cancelled || finished) return;
      try {
        const resp = await fetch(`/api/knowledge/notes?path=${encodeURIComponent(path)}`, {
          cache: "no-store",
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok || cancelled) return;
        const fresh = data.note as KnowledgeNote;
        setNote((prev) => {
          if (!prev || prev.path !== path) return prev;
          return {
            ...prev,
            ai_status: fresh.ai_status,
            ai_analysis: fresh.ai_analysis,
            ai_updated_at: fresh.ai_updated_at,
            ai_error: fresh.ai_error,
            ai_engine: fresh.ai_engine,
            ai_path: fresh.ai_path,
            ai_extracted: fresh.ai_extracted ?? prev.ai_extracted,
          };
        });
        if (fresh.ai_status === "ready" || fresh.ai_status === "failed") {
          finished = true;
          // Only sync the AI draft if the user has no unsaved edits in the panel.
          if (
            fresh.ai_status === "ready" &&
            fresh.ai_analysis !== undefined &&
            !aiDraftDirtyRef.current &&
            aiPanelNotePathRef.current === path
          ) {
            setAiDraft(fresh.ai_analysis || "");
            setAiDraftOriginal(fresh.ai_analysis || "");
          }
          void refreshTree();
        }
      } catch {
        // Ignore transient polling errors; next tick retries.
      }
    };
    const timer = setInterval(() => void poll(), 2000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [notePathForPoll, aiStatus, refreshTree]);

  const folders = useMemo(
    () => collectFolderPaths(treeData?.tree || []),
    [treeData],
  );

  const filteredTree = useMemo(
    () => filterTree(treeData?.tree || [], searchQuery),
    [treeData, searchQuery],
  );

  const searching = Boolean(searchQuery.trim());

  const toggleFolder = (path: string) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
  };

  /* ---------------- folder / note mutations ---------------- */

  const handleCreateFolder = async (rawPath: string) => {
    const path = normalizeFolderPath(rawPath);
    if (!path) return;
    setDialogBusy(true);
    setError(null);
    try {
      const resp = await fetch("/api/knowledge/folders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
      setDialog(null);
      setNotice(isZh ? `已创建文件夹 ${path}` : `Folder ${path} created`);
      expandPaths([path]);
      await refreshTree();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setDialogBusy(false);
    }
  };

  const handleCreateNote = async (rawPath: string) => {
    const path = normalizeNotePath(rawPath);
    if (!path) return;
    setDialogBusy(true);
    setError(null);
    try {
      const stem = path.split("/").pop()?.replace(/\.md$/i, "") || path;
      const content = `# ${stem}\n\n`;
      const resp = await fetch("/api/knowledge/notes", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path, content }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
      const created = data.note as KnowledgeNote;
      setDialog(null);
      expandPaths([folderOfPath(created.path)]);
      await refreshTree();
      applyLoadedNote(created);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setDialogBusy(false);
    }
  };

  const handleRenameFolder = async (oldPath: string, rawNewPath: string) => {
    const newPath = normalizeFolderPath(rawNewPath);
    if (!newPath || newPath === oldPath) {
      setDialog(null);
      return;
    }
    setDialogBusy(true);
    setError(null);
    try {
      const resp = await fetch("/api/knowledge/folders", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ old_path: oldPath, new_path: newPath }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
      setDialog(null);
      setNotice(isZh ? `已重命名为 ${newPath}` : `Renamed to ${newPath}`);
      // 同步当前打开笔记的路径（保留编辑器未保存内容）
      if (selectedPath && (selectedPath === oldPath || selectedPath.startsWith(oldPath + "/"))) {
        const nextSelected = newPath + selectedPath.slice(oldPath.length);
        setSelectedPath(nextSelected);
        setNote((prev) =>
          prev ? { ...prev, path: nextSelected, folder: folderOfPath(nextSelected) } : prev,
        );
      }
      expandPaths([newPath]);
      await refreshTree();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setDialogBusy(false);
    }
  };

  const handleDeleteFolder = async (node: KnowledgeNode) => {
    const ok = window.confirm(
      isZh
        ? `确定删除文件夹「${node.path}」？其中的所有笔记也会被删除，且无法恢复。`
        : `Delete folder "${node.path}"? All notes inside will also be deleted. This cannot be undone.`,
    );
    if (!ok) return;
    setError(null);
    try {
      const resp = await fetch(
        `/api/knowledge/folders?path=${encodeURIComponent(node.path)}&recursive=true`,
        { method: "DELETE" },
      );
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
      if (
        selectedPath &&
        (selectedPath === node.path || selectedPath.startsWith(node.path + "/"))
      ) {
        setNote(null);
        setSelectedPath(null);
        setEditorContent("");
        setBaseline("");
        setRenaming(false);
      }
      setNotice(isZh ? `已删除文件夹 ${node.path}` : `Folder ${node.path} deleted`);
      await refreshTree();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleDeleteNote = async (node: KnowledgeNode) => {
    const ok = window.confirm(
      isZh ? `确定删除笔记「${node.path}」？` : `Delete note "${node.path}"?`,
    );
    if (!ok) return;
    setError(null);
    try {
      const resp = await fetch(`/api/knowledge/notes?path=${encodeURIComponent(node.path)}`, {
        method: "DELETE",
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
      if (selectedPath === node.path || note?.path === node.path) {
        setNote(null);
        setSelectedPath(null);
        setEditorContent("");
        setBaseline("");
        setRenaming(false);
      }
      setNotice(isZh ? `已删除笔记 ${node.path}` : `Note ${node.path} deleted`);
      await refreshTree();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const triggerAiAnalysis = async (hint?: string) => {
    if (!note) return;
    const path = note.path;
    if (aiStatus === "pending" || aiStatus === "running") {
      setAiPanelOpen(true);
      return;
    }
    setAiTriggering(true);
    setError(null);
    try {
      const resp = await fetch("/api/knowledge/ai-analysis/trigger", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path, hint: hint?.trim() || undefined }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
      const updated = data.note as KnowledgeNote;
      // keyed by path in case the user switched notes while the request was in flight
      setNote((prev) => {
        if (!prev || prev.path !== path) return prev;
        return {
          ...prev,
          ai_status: updated.ai_status ?? "running",
          ai_analysis: updated.ai_analysis ?? prev.ai_analysis,
          ai_updated_at: updated.ai_updated_at ?? prev.ai_updated_at,
          ai_error: updated.ai_error,
          ai_engine: updated.ai_engine ?? prev.ai_engine,
          ai_path: updated.ai_path ?? prev.ai_path,
        };
      });
      setAiPanelOpen(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setAiTriggering(false);
    }
  };

  const handleReanalyze = async (hint: string) => {
    setDialog(null);
    await triggerAiAnalysis(hint);
  };

  const saveAiAnalysis = async () => {
    if (!note) return;
    const path = note.path;
    setAiSaving(true);
    setError(null);
    try {
      const resp = await fetch("/api/knowledge/ai-analysis", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path, content: aiDraft }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
      const saved = data.note as KnowledgeNote;
      const nextAnalysis = saved.ai_analysis ?? aiDraft;
      setAiDraft(nextAnalysis);
      setAiDraftOriginal(nextAnalysis);
      setNote((prev) => {
        if (!prev || prev.path !== path) return prev;
        return {
          ...prev,
          ai_analysis: nextAnalysis,
          ai_status: saved.ai_status ?? prev.ai_status,
          ai_updated_at: saved.ai_updated_at ?? prev.ai_updated_at,
          ai_error: saved.ai_error,
          ai_engine: saved.ai_engine ?? prev.ai_engine,
          ai_path: saved.ai_path ?? prev.ai_path,
          ai_extracted: saved.ai_extracted ?? prev.ai_extracted,
        };
      });
      setNotice(isZh ? "AI 分析已保存" : "AI analysis saved");
      void refreshTree();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setAiSaving(false);
    }
  };

  const handleMoveNote = async (oldPath: string, targetFolder: string, newName?: string) => {
    const folder = normalizeFolderPath(targetFolder);
    const name = newName?.trim() || "";
    setDialogBusy(true);
    setError(null);
    try {
      const body: Record<string, unknown> = { old_path: oldPath, target_folder: folder };
      if (name) body.new_name = name;
      const resp = await fetch("/api/knowledge/notes/move", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
      const moved = data.note as KnowledgeNote;
      setDialog(null);
      setNotice(isZh ? `已移动到 ${moved.path}` : `Moved to ${moved.path}`);
      if (selectedPath === oldPath || note?.path === oldPath) {
        setSelectedPath(moved.path);
        setNote((prev) => {
          if (!prev || prev.path !== oldPath) return moved;
          return dirty ? { ...moved, content: prev.content } : moved;
        });
        if (!dirty) {
          setEditorContent(moved.content);
          setBaseline(moved.content);
        }
        if (aiPanelNotePath === oldPath) {
          setAiPanelNotePath(moved.path);
        }
        expandPaths([folderOfPath(moved.path)]);
      }
      await refreshTree();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setDialogBusy(false);
    }
  };

  const handleNoteUploaded = (created: KnowledgeNote, isFirst: boolean) => {
    expandPaths([folderOfPath(created.path)]);
    if (isFirst) {
      applyLoadedNote(created, { force: true });
      setViewMode("preview");
      setNotice(isZh ? `已生成笔记 ${created.path}` : `Created note ${created.path}`);
      void refreshTree();
    }
  };

  const confirmRenameNote = async () => {
    if (!note) {
      setRenaming(false);
      return;
    }
    const next = normalizeNotePath(renameValue);
    if (!next || next === note.path) {
      setRenaming(false);
      return;
    }
    await saveNote({ newPath: next, silent: true });
  };

  /* ---------------- rendering helpers ---------------- */

  const renderTreeNodes = (nodes: KnowledgeNode[], depth: number): React.ReactNode =>
    nodes.map((node) => {
      const isFolder = node.kind === "folder";
      const isSelected = !isFolder && selectedPath === node.path;
      const open = expanded.has(node.path) || searching;
      const showChildren = isFolder && open && node.children.length > 0;

      return (
        <div key={node.path}>
          <div
            draggable={!isFolder}
            onDragStart={
              isFolder
                ? undefined
                : (e) => {
                    e.dataTransfer.setData("text/x-knowledge-path", node.path);
                    e.dataTransfer.setData("text/plain", node.path);
                    e.dataTransfer.effectAllowed = "move";
                    setDragNotePath(node.path);
                  }
            }
            onDragEnd={
              isFolder
                ? undefined
                : () => {
                    setDragNotePath(null);
                    setDragOverFolder(null);
                  }
            }
            onDragOver={
              isFolder
                ? (e) => {
                    if (!dragNotePath) return;
                    e.preventDefault();
                    e.dataTransfer.dropEffect = "move";
                    if (dragOverFolder !== node.path) setDragOverFolder(node.path);
                  }
                : undefined
            }
            onDragLeave={
              isFolder
                ? () => {
                    if (dragOverFolder === node.path) setDragOverFolder(null);
                  }
                : undefined
            }
            onDrop={
              isFolder
                ? (e) => {
                    const src =
                      e.dataTransfer.getData("text/x-knowledge-path") || dragNotePath;
                    if (!src) return;
                    e.preventDefault();
                    setDragNotePath(null);
                    setDragOverFolder(null);
                    void handleMoveNote(src, node.path);
                  }
                : undefined
            }
            className={cn(
              "group flex items-center gap-1 rounded-md pr-1 transition",
              isSelected ? "bg-blue-50 text-blue-700" : "text-slate-700 hover:bg-slate-50",
              isFolder && dragNotePath && "ring-1 ring-inset ring-blue-200",
              isFolder && dragOverFolder === node.path && "bg-blue-100 ring-blue-400",
            )}
            style={{ paddingLeft: 8 + depth * 14 }}
          >
            {isFolder ? (
              <Button
                type="button"
                variant="ghost"
                size="icon"
                onClick={() => toggleFolder(node.path)}
                className="h-5 w-5 shrink-0 text-slate-400 hover:text-slate-700 [&_svg]:size-3.5"
                aria-label={open ? "Collapse folder" : "Expand folder"}
              >
                {open ? <ChevronDown /> : <ChevronRight />}
              </Button>
            ) : (
              <span className="h-5 w-5 shrink-0" />
            )}

            <button
              type="button"
              onClick={() => {
                if (isFolder) toggleFolder(node.path);
                else void openNote(node.path);
              }}
              className="flex min-w-0 flex-1 items-center gap-1.5 py-1.5 text-left"
              title={node.path}
            >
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
                className={cn(
                  "truncate text-[12.5px]",
                  isFolder || isSelected ? "font-semibold" : "font-medium",
                )}
              >
                {isFolder ? node.name : node.name.replace(/\.md$/i, "")}
              </span>
              {!isFolder && node.ai_extracted && (
                <Badge
                  variant="secondary"
                  className="h-4 shrink-0 rounded px-1 py-0 text-[9px] font-semibold uppercase text-blue-700"
                >
                  AI
                </Badge>
              )}
            </button>

            {/* Hover actions */}
            <div className="flex shrink-0 items-center gap-0.5 opacity-0 transition group-hover:opacity-100">
              {isFolder ? (
                <>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    onClick={() => setDialog({ kind: "new-folder", parent: node.path })}
                    className="h-5 w-5 text-slate-400 hover:bg-blue-50 hover:text-blue-600 [&_svg]:size-3"
                    title={isZh ? "新建子文件夹" : "New subfolder"}
                  >
                    <FolderPlus />
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    onClick={() => setDialog({ kind: "new-note", parent: node.path })}
                    className="h-5 w-5 text-slate-400 hover:bg-blue-50 hover:text-blue-600 [&_svg]:size-3"
                    title={isZh ? "在此文件夹新建笔记" : "New note here"}
                  >
                    <FilePlus2 />
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    onClick={() => setDialog({ kind: "rename-folder", path: node.path })}
                    className="h-5 w-5 text-slate-400 hover:bg-blue-50 hover:text-blue-600 [&_svg]:size-3"
                    title={isZh ? "重命名文件夹" : "Rename folder"}
                  >
                    <Pencil />
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    onClick={() => void handleDeleteFolder(node)}
                    className="h-5 w-5 text-slate-400 hover:bg-rose-50 hover:text-rose-600 [&_svg]:size-3"
                    title={isZh ? "删除文件夹" : "Delete folder"}
                  >
                    <Trash2 />
                  </Button>
                </>
              ) : (
                <>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    onClick={() => setDialog({ kind: "move", path: node.path })}
                    className="h-5 w-5 text-slate-400 hover:bg-blue-50 hover:text-blue-600 [&_svg]:size-3"
                    title={isZh ? "移动文件" : "Move file"}
                  >
                    <FolderInput />
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    onClick={() => void handleDeleteNote(node)}
                    className="h-5 w-5 text-slate-400 hover:bg-rose-50 hover:text-rose-600 [&_svg]:size-3"
                    title={isZh ? "删除笔记" : "Delete note"}
                  >
                    <Trash2 />
                  </Button>
                </>
              )}
            </div>
          </div>

          {showChildren && renderTreeNodes(node.children, depth + 1)}
        </div>
      );
    });

  const breadcrumbSegments = (selectedPath || "").split("/").filter(Boolean);

  const totalFiles = treeData?.total_files ?? 0;
  const totalFolders = treeData?.total_folders ?? 0;

  const hasMeta = Boolean(
    note &&
      (note.summary ||
        note.tags.length > 0 ||
        note.source_filename ||
        note.ai_extracted ||
        note.updated_at),
  );

  const previewPlaceholder = isZh ? "空白笔记，开始输入 Markdown 吧…" : "Empty note. Start typing Markdown…";

  const viewModes = [
    { id: "edit", label: isZh ? "编辑" : "Edit", icon: Pencil },
    { id: "split", label: isZh ? "分屏" : "Split", icon: SplitSquareHorizontal },
    { id: "preview", label: isZh ? "预览" : "Preview", icon: Eye },
  ] as const;

  const editorClassName =
    "h-full w-full flex-1 resize-none rounded-none border-0 bg-white px-4 py-3 font-mono text-[13px] leading-relaxed text-slate-800 shadow-none placeholder:text-slate-400 focus-visible:ring-0 focus-visible:ring-offset-0";

  /* ---------------- render ---------------- */

  return (
    <div className="flex h-full min-h-0 flex-1 overflow-hidden bg-white">
      {/* ============ Left pane: tree ============ */}
      <aside className="flex w-[280px] shrink-0 flex-col border-r border-slate-200 bg-white">
        <div className="space-y-2 border-b border-slate-200 p-3">
          <div className="flex items-center justify-between">
            <div className="flex min-w-0 items-center gap-1.5">
              <BookOpen className="h-4 w-4 shrink-0 text-blue-600" />
              <span className="text-[13px] font-bold text-slate-900">
                {isZh ? "知识" : "Knowledge"}
              </span>
              <Badge
                variant="secondary"
                className="shrink-0 px-1.5 py-0 text-[10px] font-medium text-slate-500"
              >
                {totalFolders} {isZh ? "文件夹" : "folders"} · {totalFiles} {isZh ? "笔记" : "notes"}
              </Badge>
            </div>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              onClick={() => void refreshTree()}
              disabled={treeLoading}
              className="h-6 w-6 shrink-0 text-slate-400 hover:text-slate-700 [&_svg]:size-3.5"
              title={isZh ? "刷新" : "Refresh"}
            >
              <RefreshCw className={treeLoading ? "animate-spin" : ""} />
            </Button>
          </div>

          <div className="relative">
            <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <Input
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder={isZh ? "搜索文件夹 / 笔记 / 标签…" : "Filter folders / notes / tags…"}
              className="h-8 pl-7 pr-7 text-[12px] text-slate-800"
            />
            {searchQuery && (
              <Button
                type="button"
                variant="ghost"
                size="icon"
                onClick={() => setSearchQuery("")}
                className="absolute right-1 top-1/2 h-5 w-5 -translate-y-1/2 text-slate-400 hover:text-slate-700 [&_svg]:size-3"
              >
                <X />
              </Button>
            )}
          </div>

          <div className="flex gap-1.5">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setDialog({ kind: "new-folder", parent: "" })}
              className="h-8 flex-1 px-2 text-[11.5px] font-medium text-slate-700 hover:border-blue-300 hover:bg-blue-50 hover:text-blue-700 [&_svg]:size-3.5"
            >
              <FolderPlus />
              {isZh ? "文件夹" : "Folder"}
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setDialog({ kind: "new-note", parent: "" })}
              className="h-8 flex-1 px-2 text-[11.5px] font-medium text-slate-700 hover:border-blue-300 hover:bg-blue-50 hover:text-blue-700 [&_svg]:size-3.5"
            >
              <FilePlus2 />
              {isZh ? "笔记" : "Note"}
            </Button>
          </div>

          <Button
            type="button"
            size="sm"
            onClick={() => setShowExtract(true)}
            className="h-8 w-full text-xs font-semibold shadow-sm [&_svg]:size-3.5"
          >
            <Upload />
            {isZh ? "上传提取" : "Upload & Extract"}
          </Button>
        </div>

        <div className="flex-1 overflow-y-auto px-1.5 py-2">
          {/* Root dropzone: drag a .md note here to move it to the root folder */}
          <div
            onDragOver={(e) => {
              if (!dragNotePath) return;
              e.preventDefault();
              e.dataTransfer.dropEffect = "move";
              if (dragOverFolder !== "") setDragOverFolder("");
            }}
            onDragLeave={() => {
              if (dragOverFolder === "") setDragOverFolder(null);
            }}
            onDrop={(e) => {
              const src = e.dataTransfer.getData("text/x-knowledge-path") || dragNotePath;
              if (!src) return;
              e.preventDefault();
              setDragNotePath(null);
              setDragOverFolder(null);
              void handleMoveNote(src, "");
            }}
            className={cn(
              "mb-1 flex items-center gap-1.5 rounded-md border border-dashed px-2 py-1.5 text-[11.5px] transition",
              dragNotePath
                ? "border-blue-300 bg-blue-50/70 text-blue-700"
                : "border-transparent text-slate-400",
              dragOverFolder === "" && "border-blue-500 bg-blue-100",
            )}
            title={isZh ? "将 .md 文件拖到此处移动到根目录" : "Drag a .md file here to move it to root"}
          >
            <FolderOpen className="h-3.5 w-3.5 shrink-0" />
            <span className="font-medium">{isZh ? "根目录 /" : "Root /"}</span>
            {dragNotePath && (
              <span className="ml-auto truncate text-[10px]">
                {isZh ? "拖到此处移动到根目录" : "Drop to move to root"}
              </span>
            )}
          </div>
          {filteredTree.length === 0 ? (
            <div className="px-3 py-8 text-center">
              {searching ? (
                <div className="text-[12px] text-slate-400">
                  {isZh ? "没有匹配的文件夹或笔记" : "No matching folders or notes"}
                </div>
              ) : (
                <>
                  <div className="mx-auto mb-3 grid h-10 w-10 place-items-center rounded-xl bg-blue-50 text-blue-600">
                    <BookOpen className="h-5 w-5" />
                  </div>
                  <div className="text-[12.5px] font-semibold text-slate-700">
                    {isZh ? "还没有知识文件夹或笔记" : "No folders or notes yet"}
                  </div>
                  <p className="mt-1.5 text-[11.5px] leading-relaxed text-slate-500">
                    {isZh ? (
                      <>
                        像 Obsidian 一样用文件夹组织 Markdown 笔记，例如{" "}
                        <code className="rounded bg-slate-100 px-1 font-mono text-[10.5px]">ops/servers</code>{" "}
                        或{" "}
                        <code className="rounded bg-slate-100 px-1 font-mono text-[10.5px]">contracts/clauses</code>
                        。也可以直接上传 Word / PDF / 文本等原始材料，AI 会提取生成笔记。
                      </>
                    ) : (
                      <>
                        Organize Markdown notes in folders like Obsidian, e.g.{" "}
                        <code className="rounded bg-slate-100 px-1 font-mono text-[10.5px]">ops/servers</code>{" "}
                        or{" "}
                        <code className="rounded bg-slate-100 px-1 font-mono text-[10.5px]">contracts/clauses</code>
                        . Or upload raw Word / PDF / text materials and let AI extract a note.
                      </>
                    )}
                  </p>
                  <Button
                    type="button"
                    size="sm"
                    onClick={() => setShowExtract(true)}
                    className="mt-4 h-8 text-[11.5px] font-semibold [&_svg]:size-3.5"
                  >
                    <Upload />
                    {isZh ? "上传文件" : "Upload file"}
                  </Button>
                </>
              )}
            </div>
          ) : (
            renderTreeNodes(filteredTree, 0)
          )}
        </div>
      </aside>

      {/* ============ Right pane: editor ============ */}
      <section className="flex min-w-0 flex-1 flex-col bg-white">
        {error && (
          <div className="flex items-start justify-between gap-2 border-b border-rose-200 bg-rose-50 px-4 py-2 text-[11.5px] text-rose-700">
            <span className="break-all">{error}</span>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              onClick={() => setError(null)}
              className="h-5 w-5 shrink-0 text-rose-400 hover:bg-rose-100 hover:text-rose-700 [&_svg]:size-3.5"
            >
              <X />
            </Button>
          </div>
        )}

        {!note && (
          <div className="flex flex-1 flex-col items-center justify-center gap-2 px-6 text-center">
            {loadingNote ? (
              <>
                <Loader2 className="h-6 w-6 animate-spin text-blue-500" />
                <div className="text-[12px] text-slate-400">
                  {isZh ? "加载笔记中…" : "Loading note…"}
                </div>
              </>
            ) : (
              <>
                <div className="grid h-12 w-12 place-items-center rounded-2xl bg-slate-50 text-slate-300">
                  <FileText className="h-6 w-6" />
                </div>
                <div className="text-[13px] font-semibold text-slate-600">
                  {isZh ? "选择左侧的笔记开始编辑" : "Select a note on the left to start editing"}
                </div>
                <p className="max-w-sm text-[11.5px] leading-relaxed text-slate-400">
                  {isZh
                    ? "所有知识都以纯文件夹 + Markdown 文件存储，可在「新建项目」或「合同审查」中挂载文件夹或单篇笔记作为上下文。"
                    : "Knowledge is stored as plain folders + Markdown files. Mount folders or notes as context in projects or contract reviews."}
                </p>
              </>
            )}
          </div>
        )}

        {note && (
          <>
            {/* Top bar */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-white px-4 py-2">
              <div className="flex min-w-0 flex-1 items-center gap-1.5">
                {renaming ? (
                  <>
                    <Input
                      autoFocus
                      value={renameValue}
                      onChange={(e) => setRenameValue(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          void confirmRenameNote();
                        } else if (e.key === "Escape") {
                          setRenaming(false);
                        }
                      }}
                      className="h-7 min-w-0 flex-1 border-blue-500 font-mono text-[11.5px] text-slate-800"
                    />
                    <Button
                      type="button"
                      size="icon"
                      onClick={() => void confirmRenameNote()}
                      disabled={saving}
                      className="h-6 w-6 shrink-0 [&_svg]:size-3.5"
                      title={isZh ? "确认重命名" : "Confirm rename"}
                    >
                      <Check />
                    </Button>
                    <Button
                      type="button"
                      variant="outline"
                      size="icon"
                      onClick={() => setRenaming(false)}
                      className="h-6 w-6 shrink-0 text-slate-500 [&_svg]:size-3.5"
                      title={isZh ? "取消" : "Cancel"}
                    >
                      <X />
                    </Button>
                  </>
                ) : (
                  <>
                    <div className="flex min-w-0 items-center gap-0.5 overflow-hidden text-[11.5px]">
                      {breadcrumbSegments.map((segment, idx) => {
                        const cumulative = breadcrumbSegments.slice(0, idx + 1).join("/");
                        const isLast = idx === breadcrumbSegments.length - 1;
                        return (
                          <Fragment key={cumulative}>
                            {idx > 0 && <span className="shrink-0 text-slate-300">/</span>}
                            <button
                              type="button"
                              onClick={() => {
                                if (isLast) {
                                  setRenameValue(note.path);
                                  setRenaming(true);
                                } else {
                                  expandPaths([cumulative]);
                                }
                              }}
                              className={cn(
                                "truncate rounded px-1 py-0.5 transition hover:bg-slate-100",
                                isLast
                                  ? "font-semibold text-slate-800"
                                  : "text-slate-500 hover:text-slate-800",
                              )}
                              title={isLast ? (isZh ? "点击重命名路径" : "Click to rename path") : cumulative}
                            >
                              {segment}
                            </button>
                          </Fragment>
                        );
                      })}
                    </div>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      onClick={() => {
                        setRenameValue(note.path);
                        setRenaming(true);
                      }}
                      className="h-6 w-6 shrink-0 text-slate-400 hover:text-slate-700 [&_svg]:size-3"
                      title={isZh ? "重命名笔记路径" : "Rename note path"}
                    >
                      <Pencil />
                    </Button>
                    {dirty && (
                      <span
                        className="h-1.5 w-1.5 shrink-0 rounded-full bg-amber-500"
                        title={isZh ? "有未保存修改" : "Unsaved changes"}
                      />
                    )}
                  </>
                )}
              </div>

              <div className="flex shrink-0 items-center gap-1.5">
                {/* View mode switcher */}
                <Tabs
                  value={viewMode}
                  onValueChange={(value) => setViewMode(value as "edit" | "split" | "preview")}
                >
                  <TabsList className="h-7 rounded-md p-0.5 text-[11px]">
                    {viewModes.map((mode) => {
                      const Icon = mode.icon;
                      return (
                        <TabsTrigger
                          key={mode.id}
                          value={mode.id}
                          className="h-6 gap-1 px-2 text-[11px] text-slate-500 hover:text-slate-800 data-[state=active]:text-blue-700"
                        >
                          <Icon className="h-3 w-3" />
                          {mode.label}
                        </TabsTrigger>
                      );
                    })}
                  </TabsList>
                </Tabs>

                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setDialog({ kind: "move", path: note.path })}
                  className="h-7 px-2.5 text-[11.5px] font-medium text-slate-700 hover:border-blue-300 hover:bg-blue-50 hover:text-blue-700 [&_svg]:size-3.5"
                  title={isZh ? "移动文件" : "Move file"}
                >
                  <FolderInput />
                  {isZh ? "移动" : "Move"}
                </Button>

                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    if (aiRunning) {
                      setAiPanelOpen(true);
                      return;
                    }
                    if (aiStatus === "ready") {
                      setAiPanelOpen((open) => !open);
                      return;
                    }
                    void triggerAiAnalysis();
                  }}
                  disabled={aiTriggering || saving}
                  className={cn(
                    "h-7 gap-1 px-2.5 text-[11.5px] font-medium text-slate-700 hover:border-blue-300 hover:bg-blue-50 hover:text-blue-700",
                    aiPanelOpen && "border-blue-300 bg-blue-50 text-blue-700",
                    aiRunning && "border-blue-200 bg-blue-50/60 text-blue-700",
                  )}
                  title={isZh ? "AI 提炼分析" : "AI Analysis"}
                >
                  {aiRunning ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-blue-600" />
                  ) : (
                    <Sparkles className="h-3.5 w-3.5 text-blue-600" />
                  )}
                  {aiRunning
                    ? isZh
                      ? "AI 提炼中..."
                      : "AI analyzing..."
                    : isZh
                      ? "AI 提炼"
                      : "AI Analysis"}
                  {aiStatus === "ready" && !aiRunning && (
                    <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                  )}
                </Button>

                <Button
                  type="button"
                  size="sm"
                  onClick={() => void saveNote()}
                  disabled={saving || !dirty}
                  className="h-7 px-3 text-[11.5px] font-semibold shadow-sm [&_svg]:size-3.5"
                  title="⌘/Ctrl + S"
                >
                  {saving ? <Loader2 className="animate-spin" /> : <Save />}
                  {isZh ? "保存" : "Save"}
                </Button>
              </div>
            </div>

            {/* Notice / meta strip */}
            {notice && (
              <div className="flex items-center justify-between border-b border-emerald-200 bg-emerald-50 px-4 py-1.5 text-[11px] text-emerald-700">
                <span>{notice}</span>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  onClick={() => setNotice(null)}
                  className="h-5 w-5 text-emerald-500 hover:bg-emerald-100 [&_svg]:size-3"
                >
                  <X />
                </Button>
              </div>
            )}

            {hasMeta && (
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 border-b border-slate-200 bg-slate-50/50 px-4 py-2 text-[11px] text-slate-500">
                {note.ai_extracted && (
                  <Badge
                    variant="secondary"
                    className="gap-1 px-2 py-0.5 text-[10px] font-semibold text-blue-700"
                  >
                    <Sparkles className="h-2.5 w-2.5" />
                    {isZh ? "AI 提取" : "AI extracted"}
                  </Badge>
                )}
                {note.source_filename && (
                  <Badge
                    variant="outline"
                    className="gap-1 bg-white px-2 py-0.5 text-[10px] font-normal text-slate-600"
                  >
                    <FileText className="h-2.5 w-2.5 text-slate-400" />
                    {note.source_filename}
                  </Badge>
                )}
                {note.summary && (
                  <span className="min-w-0 max-w-full basis-full truncate text-slate-600 sm:basis-auto sm:flex-1">
                    {note.summary}
                  </span>
                )}
                {note.tags.length > 0 && (
                  <span className="flex flex-wrap items-center gap-1">
                    {note.tags.map((tag) => (
                      <Badge
                        key={tag}
                        variant="secondary"
                        className="border border-blue-200 bg-blue-50 px-2 py-0.5 text-[10px] font-medium text-blue-700"
                      >
                        #{tag}
                      </Badge>
                    ))}
                  </span>
                )}
                {note.updated_at && (
                  <span className="ml-auto shrink-0 text-[10px] text-slate-400">
                    {isZh ? "更新于 " : "Updated "}
                    {formatTime(note.updated_at)}
                  </span>
                )}
              </div>
            )}

            {/* Content area + right-half AI analysis panel */}
            <div className="flex min-h-0 flex-1">
              <div className="flex min-h-0 min-w-0 flex-1 flex-col">
                {loadingNote ? (
                  <div className="flex flex-1 items-center justify-center gap-2 text-[12px] text-slate-400">
                    <Loader2 className="h-4 w-4 animate-spin text-blue-500" />
                    {isZh ? "加载笔记中…" : "Loading note…"}
                  </div>
                ) : viewMode === "edit" ? (
                  <Textarea
                    value={editorContent}
                    onChange={(e) => setEditorContent(e.target.value)}
                    spellCheck={false}
                    placeholder={previewPlaceholder}
                    className={editorClassName}
                  />
                ) : viewMode === "split" ? (
                  <div className="grid min-h-0 flex-1 grid-cols-2 divide-x divide-slate-200">
                    <Textarea
                      value={editorContent}
                      onChange={(e) => setEditorContent(e.target.value)}
                      spellCheck={false}
                      placeholder={previewPlaceholder}
                      className={editorClassName}
                    />
                    <div className="min-h-0 overflow-y-auto bg-white">
                      {editorContent.trim() ? (
                        <MarkdownPreview content={editorContent} />
                      ) : (
                        <div className="px-6 py-5 text-[13px] text-slate-400">{previewPlaceholder}</div>
                      )}
                    </div>
                  </div>
                ) : (
                  <div className="min-h-0 flex-1 overflow-y-auto bg-white">
                    {editorContent.trim() ? (
                      <MarkdownPreview content={editorContent} />
                    ) : (
                      <div className="px-6 py-5 text-[13px] text-slate-400">{previewPlaceholder}</div>
                    )}
                  </div>
                )}
              </div>

              {aiPanelOpen && (
                <div className="flex w-1/2 min-w-[300px] shrink-0 flex-col border-l border-slate-200 bg-slate-50/40">
                  {/* Panel header */}
                  <div className="flex flex-wrap items-center gap-1.5 border-b border-slate-200 bg-white px-3 py-2">
                    <Sparkles className="h-3.5 w-3.5 shrink-0 text-blue-600" />
                    <span className="text-[12px] font-semibold text-slate-900">
                      {isZh ? "AI 提炼分析" : "AI Analysis"}
                    </span>
                    {note.ai_path && (
                      <Badge
                        variant="outline"
                        className="max-w-[180px] gap-1 bg-white px-1.5 py-0 text-[10px] font-normal text-slate-500"
                        title={note.ai_path}
                      >
                        <FileText className="h-2.5 w-2.5 shrink-0 text-slate-400" />
                        <span className="truncate">{note.ai_path}</span>
                      </Badge>
                    )}
                    <Badge
                      variant="secondary"
                      className={cn(
                        "px-1.5 py-0 text-[10px] font-semibold",
                        aiRunning
                          ? "bg-blue-50 text-blue-700"
                          : aiStatus === "ready"
                            ? "bg-emerald-50 text-emerald-700"
                            : aiStatus === "failed"
                              ? "bg-rose-50 text-rose-700"
                              : "bg-slate-100 text-slate-500",
                      )}
                    >
                      {aiRunning
                        ? isZh
                          ? "提炼中"
                          : "Running"
                        : aiStatus === "ready"
                          ? isZh
                            ? "已完成"
                            : "Ready"
                          : aiStatus === "failed"
                            ? isZh
                              ? "失败"
                              : "Failed"
                            : isZh
                              ? "未提炼"
                              : "Idle"}
                    </Badge>
                    {note.ai_engine && (
                      <Badge
                        variant="outline"
                        className="px-1.5 py-0 text-[10px] font-normal text-slate-500"
                        title={isZh ? `生成引擎：${note.ai_engine}` : `Engine: ${note.ai_engine}`}
                      >
                        {note.ai_engine}
                      </Badge>
                    )}

                    <div className="ml-auto flex items-center gap-1">
                      <Tabs
                        value={aiPanelMode}
                        onValueChange={(v) => setAiPanelMode(v as "edit" | "preview")}
                      >
                        <TabsList className="h-6 rounded-md p-0.5 text-[10px]">
                          <TabsTrigger
                            value="edit"
                            className="h-5 gap-1 px-1.5 text-[10px] text-slate-500 hover:text-slate-800 data-[state=active]:text-blue-700"
                          >
                            <Pencil className="h-2.5 w-2.5" />
                            {isZh ? "编辑" : "Edit"}
                          </TabsTrigger>
                          <TabsTrigger
                            value="preview"
                            className="h-5 gap-1 px-1.5 text-[10px] text-slate-500 hover:text-slate-800 data-[state=active]:text-blue-700"
                          >
                            <Eye className="h-2.5 w-2.5" />
                            {isZh ? "预览" : "Preview"}
                          </TabsTrigger>
                        </TabsList>
                      </Tabs>

                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => setDialog({ kind: "ai-reanalyze" })}
                        disabled={aiRunning || aiTriggering}
                        className="h-6 px-2 text-[10.5px] font-medium text-slate-700 hover:border-blue-300 hover:bg-blue-50 hover:text-blue-700 [&_svg]:size-3"
                      >
                        {aiTriggering ? (
                          <Loader2 className="h-3 w-3 animate-spin" />
                        ) : (
                          <RefreshCw />
                        )}
                        {isZh ? "重新提炼" : "Re-analyze"}
                      </Button>

                      <Button
                        type="button"
                        size="sm"
                        onClick={() => void saveAiAnalysis()}
                        disabled={aiSaving || !aiDraftDirty}
                        className="h-6 px-2 text-[10.5px] font-semibold [&_svg]:size-3"
                      >
                        {aiSaving ? <Loader2 className="h-3 w-3 animate-spin" /> : <Save />}
                        {isZh ? "保存分析" : "Save"}
                      </Button>

                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        onClick={() => setAiPanelOpen(false)}
                        className="h-6 w-6 text-slate-400 hover:text-slate-700 [&_svg]:size-3.5"
                        title={isZh ? "关闭" : "Close"}
                      >
                        <X />
                      </Button>
                    </div>
                  </div>

                  {aiRunning && (
                    <div className="flex items-center gap-2 border-b border-blue-200 bg-blue-50 px-3 py-2 text-[11px] text-blue-700">
                      <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-blue-600" />
                      <span>
                        {isZh
                          ? "AI 正在分析原文件并提取要点..."
                          : "AI is analyzing the source file and extracting key points..."}
                      </span>
                    </div>
                  )}

                  {aiStatus === "failed" && note.ai_error && (
                    <div className="border-b border-rose-200 bg-rose-50 px-3 py-2 text-[11px] text-rose-700">
                      {note.ai_error}
                    </div>
                  )}

                  <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-white">
                    {aiPanelMode === "preview" ? (
                      <div className="min-h-0 flex-1 overflow-y-auto">
                        {aiDraft.trim() ? (
                          <MarkdownPreview content={aiDraft} />
                        ) : (
                          <div className="px-4 py-5 text-[12px] text-slate-400">
                            {aiRunning
                              ? isZh
                                ? "等待 AI 生成分析结果…"
                                : "Waiting for AI analysis…"
                              : isZh
                                ? "暂无 AI 分析内容，点击「重新提炼」生成。"
                                : "No AI analysis yet. Click \"Re-analyze\" to generate."}
                          </div>
                        )}
                      </div>
                    ) : (
                      <Textarea
                        value={aiDraft}
                        onChange={(e) => setAiDraft(e.target.value)}
                        spellCheck={false}
                        placeholder={
                          aiRunning
                            ? isZh
                              ? "等待 AI 生成分析结果…"
                              : "Waiting for AI analysis…"
                            : isZh
                              ? "暂无 AI 分析内容，点击「重新提炼」生成。"
                              : "No AI analysis yet. Click \"Re-analyze\" to generate."
                        }
                        className="h-full w-full flex-1 resize-none rounded-none border-0 bg-white px-3 py-2.5 font-mono text-[12px] leading-relaxed text-slate-800 shadow-none placeholder:text-slate-400 focus-visible:ring-0 focus-visible:ring-offset-0"
                      />
                    )}
                  </div>
                </div>
              )}
            </div>
          </>
        )}
      </section>

      {/* ============ Dialogs ============ */}
      {dialog?.kind === "new-folder" && (
        <PromptDialog
          title={isZh ? "新建文件夹" : "New Folder"}
          label={
            isZh
              ? "文件夹路径（支持多级，例如 ops/servers）"
              : "Folder path (nested allowed, e.g. ops/servers)"
          }
          initialValue={dialog.parent ? `${dialog.parent}/` : ""}
          placeholder={isZh ? "例如 ops/servers" : "e.g. ops/servers"}
          confirmLabel={isZh ? "创建" : "Create"}
          cancelLabel={isZh ? "取消" : "Cancel"}
          busy={dialogBusy}
          onCancel={() => setDialog(null)}
          onConfirm={(value) => void handleCreateFolder(value)}
        />
      )}

      {dialog?.kind === "new-note" && (
        <PromptDialog
          title={isZh ? "新建笔记" : "New Note"}
          label={
            isZh
              ? "笔记路径（相对根目录，例如 ops/servers/checklist）"
              : "Note path (relative to root, e.g. ops/servers/checklist)"
          }
          initialValue={dialog.parent ? `${dialog.parent}/` : ""}
          placeholder={isZh ? "例如 ops/servers/server-inventory" : "e.g. ops/servers/server-inventory"}
          confirmLabel={isZh ? "创建" : "Create"}
          cancelLabel={isZh ? "取消" : "Cancel"}
          busy={dialogBusy}
          onCancel={() => setDialog(null)}
          onConfirm={(value) => void handleCreateNote(value)}
        />
      )}

      {dialog?.kind === "rename-folder" && (
        <PromptDialog
          title={isZh ? "重命名文件夹" : "Rename Folder"}
          label={isZh ? "新的文件夹路径" : "New folder path"}
          initialValue={dialog.path}
          confirmLabel={isZh ? "保存" : "Save"}
          cancelLabel={isZh ? "取消" : "Cancel"}
          busy={dialogBusy}
          onCancel={() => setDialog(null)}
          onConfirm={(value) => void handleRenameFolder(dialog.path, value)}
        />
      )}

      {dialog?.kind === "move" && (
        <MoveDialog
          sourcePath={dialog.path}
          folders={folders}
          isZh={isZh}
          busy={dialogBusy}
          onCancel={() => setDialog(null)}
          onConfirm={(targetFolder, newName) =>
            void handleMoveNote(dialog.path, targetFolder, newName)
          }
        />
      )}

      {dialog?.kind === "ai-reanalyze" && (
        <PromptDialog
          title={isZh ? "重新提炼 AI 分析" : "Re-analyze with AI"}
          label={
            isZh
              ? "提炼提示（可选，例如：提取服务器 IP、端口与运维红线）"
              : "Hint (optional, e.g. extract server IPs, ports & guardrails)"
          }
          placeholder={
            isZh
              ? "例如：补充目录结构，突出风险条款与关键阈值"
              : "e.g. add a table of contents and highlight key thresholds"
          }
          confirmLabel={isZh ? "开始提炼" : "Re-analyze"}
          cancelLabel={isZh ? "取消" : "Cancel"}
          busy={aiTriggering}
          allowEmpty
          onCancel={() => setDialog(null)}
          onConfirm={(value) => void handleReanalyze(value)}
        />
      )}

      {showExtract && (
        <ExtractModal
          folders={folders}
          initialFolder={selectedPath ? folderOfPath(selectedPath) : ""}
          onClose={() => setShowExtract(false)}
          onNoteUploaded={handleNoteUploaded}
        />
      )}
    </div>
  );
}

function contentBaseline(savedContent: string, sentContent: string): string {
  // 若服务端原样保存，则以发送内容为基线，避免误报“未保存”
  return savedContent === sentContent ? sentContent : savedContent;
}
