from __future__ import annotations

import base64
import binascii
import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

import httpx

from inno_scout.config import AppSettings
from inno_scout.contracts.models import (
    ContractIndex,
    ReviewRecord,
    ReviewReport,
    ReviewStatus,
    RuntimeKind,
)
from inno_scout.contracts.pipeline import ReviewComputation, compute_review
from inno_scout.contracts.report import export_annotated_docx, render_markdown
from inno_scout.contracts.runtime.builtin import BuiltinContractRuntime
from inno_scout.contracts.store import ContractStore
from inno_scout.engines import CLI_ENGINE_KINDS, probe_engine
from inno_scout.engines.proc import run_cli_process
from inno_scout.knowledge import KnowledgeStore

# 透传给沙箱容器的环境变量（模型凭据 / 网关 / 代理 / 模型覆盖等）
_SANDBOX_ENV_KEYS: tuple[str, ...] = (
    "LLM_API_KEY",
    "LLM_BASE_URL",
    "LLM_MODEL",
    "LLM_TIMEOUT_SECONDS",
    "MOCK_AI",
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_MODEL",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "http_proxy",
    "https_proxy",
    "NO_PROXY",
    "no_proxy",
    "CONTRACT_CODEX_MODEL",
    "CONTRACT_CLAUDE_MODEL",
    "CONTRACT_ENGINE_TIMEOUT_SECONDS",
)


def detect_source_type(filename: str) -> str:
    suffix = Path(filename or "").suffix.lower()
    if suffix == ".docx":
        return "docx"
    if suffix == ".pdf":
        return "pdf"
    return "text"


def decode_base64_content(content_base64: str) -> bytes:
    """解码上传的合同内容（支持 data URL 前缀与带空白换行的 base64）。"""
    raw = (content_base64 or "").strip()
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    raw = "".join(raw.split())
    try:
        return base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("content_base64 不是合法的 base64 内容") from exc


def detect_sandbox_volume() -> str:
    """从 /proc/self/mountinfo 推断 /app/data 挂载的 Docker 命名卷。

    容器内 /app/data 由 compose 命名卷（如 inno-scout_scout_data）挂载时，
    mountinfo 的挂载源会包含 /volumes/<卷名>/_data；识别出卷名后，
    控制面拉起沙箱容器时可直接挂同一个卷。
    """
    try:
        for line in Path("/proc/self/mountinfo").read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) <= 9 or parts[4] != "/app/data":
                continue
            try:
                dash = parts.index("-")
            except ValueError:
                continue
            source = parts[dash + 2] if len(parts) > dash + 2 else ""
            if "/volumes/" in source:
                tail = source.split("/volumes/", 1)[1]
                return tail.split("/", 1)[0]
    except Exception:  # noqa: BLE001
        pass
    return ""


class ContractReviewService:
    """合同审查编排服务：解析 → 路由 Runtime → 确定性锚点校验 → 交付物 → 回调。

    sandbox 模式（auto/docker）：每个审查任务在独立的一次性 Docker 沙箱容器内执行
    `inno-scout contract-sandbox` 子命令；不可用时退化为进程内 asyncio 执行。
    并发上限由 ReviewScheduler（X 个槽位）保证。
    """

    def __init__(self, settings: AppSettings, store: ContractStore, *, mock_ai: bool = False) -> None:
        self.settings = settings
        self.store = store
        self.mock_ai = mock_ai
        self._builtin = BuiltinContractRuntime(settings, mock_ai=mock_ai)
        self._docker_ready: bool | None = None
        self.knowledge_store = KnowledgeStore(self.store.db_path.parent / "knowledge")

    def resolve_knowledge_context(self, mounts: list[str]) -> str:
        """解析合同审查挂载的知识库路径并返回 Markdown 上下文。"""
        if not mounts:
            return ""
        try:
            return self.knowledge_store.resolve_mounts(mounts).context_markdown
        except Exception:  # noqa: BLE001 - 知识库解析失败不应阻塞审查
            return ""

    # --- runtimes ---

    def runtime_catalog(self) -> list[dict[str, Any]]:
        """返回可用 Runtime 清单（探测 CLI 是否安装）。"""
        builtin_detail = (
            "规则引擎兜底（MOCK_AI=true 或未配置 LLM_API_KEY）"
            if self._builtin.mock_ai
            else f"PydanticAI Multi-Agent + Tools（{self.settings.llm_model}）"
        )
        items: list[dict[str, Any]] = [
            {
                "kind": RuntimeKind.BUILTIN.value,
                "label": "内置多专家 Agent（PydanticAI）",
                "available": True,
                "version": "",
                "detail": builtin_detail,
                "default": True,
            }
        ]
        for kind in CLI_ENGINE_KINDS:
            probe = probe_engine(kind).model_dump(mode="json")
            probe["label"] = "Codex CLI 引擎" if kind == "codex" else "Claude Code CLI 引擎"
            probe["default"] = False
            items.append(probe)
        return items

    # --- sandbox (docker 容器 / 进程内) ---

    def _resolve_sandbox_volume(self) -> str:
        configured = (self.settings.contract_sandbox_volume or "").strip()
        if configured:
            return configured
        detected = detect_sandbox_volume()
        if detected:
            return detected
        return os.environ.get("CONTRACT_SANDBOX_VOLUME", "").strip()

    def _sandbox_image(self) -> str:
        image = (self.settings.contract_sandbox_image or "").strip()
        return image or os.environ.get("CONTRACT_SANDBOX_IMAGE", "").strip() or "inno-scout:latest"

    def _docker_sandbox_ready(self) -> bool:
        """Docker 沙箱是否可用：docker CLI 存在 + daemon 可达 + 能确定共享卷。"""
        if self._docker_ready is not None:
            return self._docker_ready
        ok = False
        if shutil.which("docker") and self._resolve_sandbox_volume():
            try:
                proc = subprocess.run(
                    ["docker", "info", "--format", "{{.ServerVersion}}"],
                    capture_output=True,
                    text=True,
                    timeout=8,
                )
                ok = proc.returncode == 0 and bool((proc.stdout or "").strip())
            except Exception:  # noqa: BLE001
                ok = False
        self._docker_ready = ok
        return ok

    def sandbox_backend(self) -> str:
        """解析当前应使用的沙箱后端：'docker'（独立容器）或 'process'（进程内）。"""
        mode = (self.settings.contract_sandbox_mode or "auto").strip().lower()
        if mode == "process":
            return "process"
        if mode == "docker":
            if not self._docker_sandbox_ready():
                raise RuntimeError(
                    "CONTRACT_SANDBOX_MODE=docker，但 Docker 不可用或无法确定共享卷"
                    "（需挂载 /var/run/docker.sock 且设置 CONTRACT_SANDBOX_VOLUME）"
                )
            return "docker"
        return "docker" if self._docker_sandbox_ready() else "process"

    def sandbox_status(self) -> dict[str, Any]:
        """供 API 展示当前沙箱后端/并发配置（不抛异常）。"""
        mode = (self.settings.contract_sandbox_mode or "auto").strip().lower() or "auto"
        try:
            backend = self.sandbox_backend()
        except Exception:  # noqa: BLE001
            backend = "process"
        return {
            "mode": mode,
            "backend": backend,
            "max_concurrency": max(1, int(self.settings.contract_max_concurrent)),
            "volume": self._resolve_sandbox_volume(),
            "image": self._sandbox_image(),
        }

    def _sandbox_env_args(self) -> list[str]:
        args: list[str] = []
        for key in _SANDBOX_ENV_KEYS:
            if key == "MOCK_AI" and self.mock_ai:
                continue
            value = os.environ.get(key)
            if value:
                args += ["-e", f"{key}={value}"]
        if self.mock_ai:
            args += ["-e", "MOCK_AI=true"]
        return args

    def build_docker_sandbox_command(
        self,
        *,
        review_id: int,
        request_rel: str,
        result_rel: str,
        container_name: str,
    ) -> list[str]:
        """构造一次性沙箱容器（docker run）命令。"""
        volume = self._resolve_sandbox_volume()
        cmd: list[str] = [
            "docker",
            "run",
            "--rm",
            "--name",
            container_name,
            "--label",
            "inno-scout.sandbox=true",
            "--label",
            f"inno-scout.review-id={review_id}",
            "--add-host",
            "host.docker.internal:host-gateway",
            "-v",
            f"{volume}:/app/data",
            *self._sandbox_env_args(),
        ]
        memory = (self.settings.contract_sandbox_memory or "").strip()
        if memory:
            cmd += ["--memory", memory]
        cpus = (self.settings.contract_sandbox_cpus or "").strip()
        if cpus:
            cmd += ["--cpus", cpus]
        cmd += [
            self._sandbox_image(),
            "contract-sandbox",
            "--data-root",
            "/app/data",
            "--request",
            f"/app/data/{request_rel}",
            "--result",
            f"/app/data/{result_rel}",
        ]
        return cmd

    async def _compute_in_docker_sandbox(
        self,
        record: ReviewRecord,
        *,
        knowledge_context: str = "",
    ) -> tuple[ReviewComputation, dict[str, Any]]:
        """在独立沙箱容器中执行一次审查计算，并回收 report / index / audit。"""
        review_id = record.id
        data_root = self.store.db_path.parent.resolve()
        review_dir = self.store.review_dir(review_id).resolve()
        original_path = self.store.original_path(review_id)
        if original_path is None:
            raise RuntimeError("找不到合同原件文件")

        rel_dir = review_dir.relative_to(data_root).as_posix()
        original_rel = original_path.resolve().relative_to(data_root).as_posix()
        request_rel = f"{rel_dir}/sandbox_request.json"
        result_rel = f"{rel_dir}/sandbox_result.json"
        request_path = data_root / request_rel
        result_path = data_root / result_rel
        request_path.write_text(
            json.dumps(
                {
                    "review_id": review_id,
                    "title": record.title,
                    "filename": record.filename,
                    "runtime": record.runtime,
                    "original_rel": original_rel,
                    "knowledge_mounts": list(record.knowledge_mounts),
                    "knowledge_context": knowledge_context,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        result_path.unlink(missing_ok=True)

        container_name = f"inno-scout-sbx-{review_id}-{uuid.uuid4().hex[:8]}"
        cmd = self.build_docker_sandbox_command(
            review_id=review_id,
            request_rel=request_rel,
            result_rel=result_rel,
            container_name=container_name,
        )
        timeout_seconds = float(self.settings.contract_sandbox_timeout_seconds)
        res = await run_cli_process(cmd, timeout_seconds=timeout_seconds)
        sandbox_meta = {
            "container": container_name,
            "image": self._sandbox_image(),
            "exit_code": res.exit_code,
            "duration_ms": res.duration_ms,
            "timed_out": res.timed_out,
        }
        if res.timed_out:
            with contextlib.suppress(Exception):
                await run_cli_process(
                    ["docker", "rm", "-f", container_name], timeout_seconds=15
                )
            raise RuntimeError(f"沙箱容器超时（>{timeout_seconds:.0f}s）已强制终止")

        payload: dict[str, Any] | None = None
        if result_path.exists():
            try:
                payload = json.loads(result_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                payload = None
        if payload is None:
            detail = (res.stderr or res.stdout or "").strip()[-500:]
            raise RuntimeError(f"沙箱容器未产出结果（exit {res.exit_code}）：{detail}")
        if not payload.get("ok"):
            raise RuntimeError(str(payload.get("error") or "沙箱容器执行失败")[:1500])

        report = ReviewReport.model_validate(payload["report"])
        index = ContractIndex.model_validate(payload.get("index") or {})
        audit = list(payload.get("audit") or [])
        return ReviewComputation(report=report, index=index, audit=audit), sandbox_meta

    # --- create ---

    def create_review(
        self,
        *,
        title: str,
        filename: str,
        data: bytes,
        runtime: str = RuntimeKind.BUILTIN.value,
        project_id: int | None = None,
        callback_url: str = "",
        knowledge_mounts: list[str] | None = None,
    ) -> ReviewRecord:
        if not filename.strip():
            raise ValueError("filename 不能为空")
        max_bytes = max(1, int(self.settings.contract_max_upload_mb)) * 1024 * 1024
        if len(data) == 0:
            raise ValueError("上传内容为空")
        if len(data) > max_bytes:
            raise ValueError(f"上传文件超过 {self.settings.contract_max_upload_mb}MB 限制")
        runtime = (runtime or RuntimeKind.BUILTIN.value).strip()
        if runtime not in (RuntimeKind.BUILTIN.value, *CLI_ENGINE_KINDS):
            raise ValueError(f"未知的审查引擎: {runtime}")

        source_type = detect_source_type(filename)
        sha = hashlib.sha256(data).hexdigest()
        record = self.store.create_review(
            title=title.strip() or Path(filename).stem or "未命名合同",
            filename=filename,
            source_type=source_type,
            file_sha256=sha,
            runtime=runtime,
            project_id=project_id,
            callback_url=callback_url.strip(),
            knowledge_mounts=knowledge_mounts,
        )
        self.store.save_original(record.id, filename, data)
        self.store.add_audit(
            record.id,
            "uploaded",
            {
                "filename": filename,
                "bytes": len(data),
                "sha256": sha,
                "runtime": runtime,
                "knowledge_mounts": list(record.knowledge_mounts),
            },
        )
        return record

    # --- main pipeline ---

    async def run_review(self, review_id: int, *, slot: str | None = None) -> ReviewRecord:
        """执行一个审查任务（由 ReviewScheduler 的某个沙箱槽位调用）。"""
        store = self.store
        record = store.get_review(review_id)
        if record is None:
            raise ValueError(f"审查记录不存在: {review_id}")

        started = time.perf_counter()
        store.update_status(review_id, ReviewStatus.RUNNING)
        store.add_audit(
            review_id, "runtime_started", {"runtime": record.runtime, "slot": slot or "process"}
        )
        try:
            original = store.read_original(review_id)
            if original is None:
                raise RuntimeError("找不到合同原件文件")

            knowledge_context = self.resolve_knowledge_context(record.knowledge_mounts)
            backend = self.sandbox_backend()
            sandbox_meta: dict[str, Any] | None = None
            if backend == "docker":
                comp, sandbox_meta = await self._compute_in_docker_sandbox(
                    record, knowledge_context=knowledge_context
                )
                store.add_audit(review_id, "sandbox_container", sandbox_meta)
            else:
                comp = await compute_review(
                    self.settings,
                    review_id=review_id,
                    title=record.title,
                    filename=record.filename,
                    original=original,
                    runtime=record.runtime,
                    mock_ai=self.mock_ai,
                    knowledge_context=knowledge_context,
                )

            for event in comp.audit:
                store.add_audit(
                    review_id, str(event.get("event") or "event"), event.get("payload") or {}
                )

            report = comp.report
            index = comp.index
            store.write_artifact_json(review_id, "index.json", index.model_dump(mode="json"))
            store.save_report(report)

            md = render_markdown(report, index)
            store.write_artifact(review_id, "report.md", md.encode("utf-8"))
            store.write_artifact_json(review_id, "report.json", report.model_dump(mode="json"))

            if record.source_type == "docx":
                try:
                    annotated = export_annotated_docx(original, report)
                    store.write_artifact(review_id, "annotated.docx", annotated)
                    store.add_audit(review_id, "docx_annotated", {"comments": len(report.risks)})
                except Exception as exc:  # noqa: BLE001
                    store.add_audit(review_id, "docx_annotate_failed", {"error": str(exc)[:300]})

            duration_ms = round((time.perf_counter() - started) * 1000, 1)
            store.add_audit(
                review_id,
                "completed",
                {
                    "overall_risk": report.overall_risk.value,
                    "risks": len(report.risks),
                    "duration_ms": duration_ms,
                    "sandbox": backend,
                    "slot": slot or "process",
                },
            )
            refreshed = store.get_review(review_id)
            if record.callback_url:
                await self._send_callback(record.callback_url, report)
                refreshed = store.get_review(review_id)
            assert refreshed is not None
            return refreshed
        except Exception as exc:  # noqa: BLE001
            store.fail_review(review_id, str(exc))
            store.add_audit(review_id, "failed", {"error": str(exc)[:800]})
            failed = store.get_review(review_id)
            assert failed is not None
            return failed

    async def _send_callback(self, url: str, report: ReviewReport) -> None:
        payload = {
            "event": "contract_review.completed",
            "review_id": report.review_id,
            "title": report.title,
            "filename": report.filename,
            "runtime": report.runtime,
            "overall_risk": report.overall_risk.value,
            "summary": report.summary,
            "risks": [risk.model_dump(mode="json") for risk in report.risks],
        }
        headers = {"Content-Type": "application/json"}
        token = self.settings.contract_webhook_token.strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.post(url, json=payload, headers=headers)
            self.store.add_audit(
                report.review_id,
                "callback_sent",
                {"url": url[:200], "status": response.status_code},
            )
        except Exception as exc:  # noqa: BLE001
            self.store.add_audit(
                report.review_id,
                "callback_failed",
                {"url": url[:200], "error": str(exc)[:300]},
            )
