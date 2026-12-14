from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from inno_scout.plugins.models import (
    PluginRecord,
    PluginRuntime,
    PluginSecretSummary,
)

DEFAULT_PYTHON_MD = """# HTTP 延迟探针插件 (Python)

## 作用
检查目标 URL 的连通性与响应耗时，并输出结构化 JSON 结果，供 AI 巡查研判使用。

## 所需 API Keys
- `TARGET_API_KEY`（可选）：访问受保护接口时附加的 Bearer Token。

## 输入 (`PLUGIN_INPUT_JSON`)
```json
{
  "url": "https://httpbin.org/status/200"
}
```
"""

DEFAULT_PYTHON_SCRIPT = """import json
import os
import time
import urllib.request

payload = json.loads(os.environ.get("PLUGIN_INPUT_JSON") or "{}")
url = payload.get("url", "https://httpbin.org/status/200")
api_key = os.environ.get("TARGET_API_KEY", "")

headers = {"User-Agent": "inno-scout-plugin/1.0"}
if api_key:
    headers["Authorization"] = f"Bearer {api_key}"

req = urllib.request.Request(url, headers=headers)
t0 = time.perf_counter()
with urllib.request.urlopen(req, timeout=10) as resp:
    status_code = resp.status
elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)

print(json.dumps({
    "ok": status_code == 200,
    "url": url,
    "status_code": status_code,
    "latency_ms": elapsed_ms,
    "has_api_key": bool(api_key),
}, ensure_ascii=False))
"""

DEFAULT_TS_MD = """# 服务响应头审计插件 (TypeScript)

## 作用
使用 TypeScript (Node 22 原生执行) 检查目标服务的 HTTP 响应头是否包含推荐安全头。

## 所需 API Keys
- `CUSTOM_AUTH_TOKEN`（可选）：自定义鉴权 Token。

## 输入 (`PLUGIN_INPUT_JSON`)
```json
{
  "url": "https://example.com"
}
```
"""

DEFAULT_TS_SCRIPT = """interface PluginInput {
  url?: string;
}

const rawInput = process.env.PLUGIN_INPUT_JSON || "{}";
const input: PluginInput = JSON.parse(rawInput);
const url = input.url || "https://example.com";
const token = process.env.CUSTOM_AUTH_TOKEN || "";

const headers: Record<string, string> = {};
if (token) {
  headers["Authorization"] = `Bearer ${token}`;
}

const start = performance.now();
const res = await fetch(url, { headers });
const latencyMs = Math.round((performance.now() - start) * 10) / 10;

const required = ["strict-transport-security", "x-content-type-options", "x-frame-options"];
const missing = required.filter((h) => !res.headers.has(h));

console.log(
  JSON.stringify({
    ok: res.ok && missing.length === 0,
    url,
    status: res.status,
    latency_ms: latencyMs,
    missing_security_headers: missing,
    has_token: Boolean(token),
  })
);
"""


def mask_secret(plain: str) -> str:
    clean = plain.strip()
    if len(clean) <= 6:
        return "*" * max(4, len(clean))
    return f"{clean[:3]}{'*' * 6}{clean[-3:]}"


def _derive_keystream(master_key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hashlib.sha256(master_key + nonce + counter.to_bytes(4, "big")).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def encrypt_secret(plain: str, master_secret: str) -> str:
    """使用纯标准库 SHA-256 流加密 + HMAC-SHA256 认证加密保护插件 API Key。"""
    key = hashlib.sha256(f"inno-scout-plugin-enc:{master_secret}".encode()).digest()
    mac_key = hashlib.sha256(f"inno-scout-plugin-mac:{master_secret}".encode()).digest()
    nonce = secrets.token_bytes(16)
    pt = plain.encode("utf-8")
    ks = _derive_keystream(key, nonce, len(pt))
    ct = bytes(a ^ b for a, b in zip(pt, ks, strict=True))
    tag = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(nonce + tag + ct).decode("ascii")


def decrypt_secret(cipher_b64: str, master_secret: str) -> str:
    raw = base64.urlsafe_b64decode(cipher_b64.encode("ascii"))
    if len(raw) < 48:
        raise ValueError("Invalid encrypted secret payload")
    nonce, tag, ct = raw[:16], raw[16:48], raw[48:]
    key = hashlib.sha256(f"inno-scout-plugin-enc:{master_secret}".encode()).digest()
    mac_key = hashlib.sha256(f"inno-scout-plugin-mac:{master_secret}".encode()).digest()
    expected = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("Secret integrity check failed")
    ks = _derive_keystream(key, nonce, len(ct))
    pt = bytes(a ^ b for a, b in zip(ct, ks, strict=True))
    return pt.decode("utf-8")


def _slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "-", text.strip().lower()).strip("-")
    return s or f"plugin-{secrets.token_hex(3)}"


class PluginStore:
    """SQLite 插件与加密 API Key 存储。"""

    def __init__(self, db_path: Path, *, master_secret: str) -> None:
        self.db_path = db_path
        self.master_secret = master_secret or "inno-scout-default-master-key"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()
        self._seed_examples_if_empty()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS plugins (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    slug TEXT UNIQUE NOT NULL,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    runtime TEXT NOT NULL DEFAULT 'python',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    plugin_md TEXT NOT NULL DEFAULT '',
                    script_code TEXT NOT NULL DEFAULT '',
                    timeout_seconds INTEGER NOT NULL DEFAULT 30,
                    last_run_at TEXT,
                    last_run_ok INTEGER,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS plugin_secrets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    plugin_id INTEGER NOT NULL,
                    key_name TEXT NOT NULL,
                    encrypted_value TEXT NOT NULL,
                    masked_value TEXT NOT NULL,
                    is_secret INTEGER NOT NULL DEFAULT 1,
                    description TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL,
                    UNIQUE(plugin_id, key_name)
                )
                """
            )
            existing_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(plugin_secrets)").fetchall()
            }
            if "is_secret" not in existing_cols:
                conn.execute(
                    "ALTER TABLE plugin_secrets ADD COLUMN is_secret INTEGER NOT NULL DEFAULT 1"
                )

    def _seed_examples_if_empty(self) -> None:
        with self._connect() as conn:
            existing = conn.execute("SELECT id FROM plugins LIMIT 1").fetchone()
            if existing is not None:
                return
            now = datetime.now(UTC).isoformat()
            conn.execute(
                """
                INSERT INTO plugins (
                    slug, name, description, runtime, enabled,
                    plugin_md, script_code, timeout_seconds, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 1, ?, ?, 20, ?, ?)
                """,
                (
                    "http-latency-probe",
                    "HTTP 延迟探针 (Python)",
                    "示例 Python 插件：检测接口状态码与响应耗时",
                    PluginRuntime.PYTHON.value,
                    DEFAULT_PYTHON_MD,
                    DEFAULT_PYTHON_SCRIPT,
                    now,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO plugins (
                    slug, name, description, runtime, enabled,
                    plugin_md, script_code, timeout_seconds, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 1, ?, ?, 20, ?, ?)
                """,
                (
                    "security-headers-audit",
                    "安全响应头审计 (TypeScript)",
                    "示例 TypeScript 插件：检查 HTTP 安全响应头配置",
                    PluginRuntime.TYPESCRIPT.value,
                    DEFAULT_TS_MD,
                    DEFAULT_TS_SCRIPT,
                    now,
                    now,
                ),
            )

    def _load_secret_summaries(self, conn: sqlite3.Connection, plugin_id: int) -> list[PluginSecretSummary]:
        rows = conn.execute(
            """
            SELECT id, plugin_id, key_name, masked_value, is_secret, description, updated_at
            FROM plugin_secrets
            WHERE plugin_id = ?
            ORDER BY key_name ASC
            """,
            (plugin_id,),
        ).fetchall()
        return [
            PluginSecretSummary(
                id=int(r["id"]),
                plugin_id=int(r["plugin_id"]),
                key_name=str(r["key_name"]),
                masked_value=str(r["masked_value"]),
                is_secret=bool(r["is_secret"]),
                description=str(r["description"] or ""),
                updated_at=datetime.fromisoformat(r["updated_at"]),
            )
            for r in rows
        ]

    def _row_to_plugin(self, conn: sqlite3.Connection, row: sqlite3.Row) -> PluginRecord:
        pid = int(row["id"])
        return PluginRecord(
            id=pid,
            slug=str(row["slug"]),
            name=str(row["name"]),
            description=str(row["description"] or ""),
            runtime=PluginRuntime(row["runtime"]),
            enabled=bool(row["enabled"]),
            plugin_md=str(row["plugin_md"] or ""),
            script_code=str(row["script_code"] or ""),
            timeout_seconds=int(row["timeout_seconds"]),
            secrets=self._load_secret_summaries(conn, pid),
            last_run_at=datetime.fromisoformat(row["last_run_at"]) if row["last_run_at"] else None,
            last_run_ok=bool(row["last_run_ok"]) if row["last_run_ok"] is not None else None,
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )

    def list_plugins(self) -> list[PluginRecord]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM plugins ORDER BY id DESC").fetchall()
            return [self._row_to_plugin(conn, r) for r in rows]

    def get_plugin(self, plugin_id: int) -> PluginRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM plugins WHERE id = ?", (plugin_id,)).fetchone()
            return self._row_to_plugin(conn, row) if row else None

    def create_plugin(
        self,
        *,
        name: str,
        slug: str = "",
        description: str = "",
        runtime: PluginRuntime = PluginRuntime.PYTHON,
        plugin_md: str = "",
        script_code: str = "",
        timeout_seconds: int = 30,
    ) -> PluginRecord:
        now = datetime.now(UTC).isoformat()
        final_slug = _slugify(slug or name)
        final_md = plugin_md or (
            DEFAULT_PYTHON_MD if runtime == PluginRuntime.PYTHON else DEFAULT_TS_MD
        )
        final_code = script_code or (
            DEFAULT_PYTHON_SCRIPT if runtime == PluginRuntime.PYTHON else DEFAULT_TS_SCRIPT
        )
        with self._connect() as conn:
            existing = conn.execute("SELECT id FROM plugins WHERE slug = ?", (final_slug,)).fetchone()
            if existing is not None:
                final_slug = f"{final_slug}-{secrets.token_hex(2)}"
            cur = conn.execute(
                """
                INSERT INTO plugins (
                    slug, name, description, runtime, enabled,
                    plugin_md, script_code, timeout_seconds, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
                """,
                (
                    final_slug,
                    name.strip(),
                    description.strip(),
                    runtime.value,
                    final_md,
                    final_code,
                    max(3, min(timeout_seconds, 120)),
                    now,
                    now,
                ),
            )
            pid = int(cur.lastrowid or 0)
            row = conn.execute("SELECT * FROM plugins WHERE id = ?", (pid,)).fetchone()
            return self._row_to_plugin(conn, row)

    def update_plugin(
        self,
        plugin_id: int,
        *,
        name: str | None = None,
        description: str | None = None,
        runtime: PluginRuntime | None = None,
        enabled: bool | None = None,
        plugin_md: str | None = None,
        script_code: str | None = None,
        timeout_seconds: int | None = None,
    ) -> PluginRecord | None:
        current = self.get_plugin(plugin_id)
        if current is None:
            return None
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE plugins
                SET name = ?, description = ?, runtime = ?, enabled = ?,
                    plugin_md = ?, script_code = ?, timeout_seconds = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    name.strip() if name is not None else current.name,
                    description.strip() if description is not None else current.description,
                    (runtime or current.runtime).value,
                    int(enabled if enabled is not None else current.enabled),
                    plugin_md if plugin_md is not None else current.plugin_md,
                    script_code if script_code is not None else current.script_code,
                    max(3, min(timeout_seconds or current.timeout_seconds, 120)),
                    now,
                    plugin_id,
                ),
            )
            row = conn.execute("SELECT * FROM plugins WHERE id = ?", (plugin_id,)).fetchone()
            return self._row_to_plugin(conn, row)

    def delete_plugin(self, plugin_id: int) -> bool:
        with self._connect() as conn:
            conn.execute("DELETE FROM plugin_secrets WHERE plugin_id = ?", (plugin_id,))
            cur = conn.execute("DELETE FROM plugins WHERE id = ?", (plugin_id,))
            return cur.rowcount > 0

    def upsert_secret(
        self,
        plugin_id: int,
        *,
        key_name: str,
        value: str,
        is_secret: bool = True,
        description: str = "",
    ) -> PluginRecord | None:
        clean_key = re.sub(r"[^A-Za-z0-9_]", "_", key_name.strip()).upper()
        if not clean_key:
            raise ValueError("环境变量名称不合法")
        now = datetime.now(UTC).isoformat()
        enc = encrypt_secret(value, self.master_secret)
        display_val = mask_secret(value) if is_secret else value.strip()
        with self._connect() as conn:
            exists = conn.execute("SELECT id FROM plugins WHERE id = ?", (plugin_id,)).fetchone()
            if exists is None:
                return None
            conn.execute(
                """
                INSERT INTO plugin_secrets (
                    plugin_id, key_name, encrypted_value, masked_value,
                    is_secret, description, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(plugin_id, key_name) DO UPDATE SET
                    encrypted_value = excluded.encrypted_value,
                    masked_value = excluded.masked_value,
                    is_secret = excluded.is_secret,
                    description = excluded.description,
                    updated_at = excluded.updated_at
                """,
                (plugin_id, clean_key, enc, display_val, int(is_secret), description.strip(), now),
            )
            conn.execute("UPDATE plugins SET updated_at = ? WHERE id = ?", (now, plugin_id))
            row = conn.execute("SELECT * FROM plugins WHERE id = ?", (plugin_id,)).fetchone()
            return self._row_to_plugin(conn, row)

    def delete_secret(self, plugin_id: int, key_name: str) -> PluginRecord | None:
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM plugin_secrets WHERE plugin_id = ? AND key_name = ?",
                (plugin_id, key_name.strip().upper()),
            )
            conn.execute("UPDATE plugins SET updated_at = ? WHERE id = ?", (now, plugin_id))
            row = conn.execute("SELECT * FROM plugins WHERE id = ?", (plugin_id,)).fetchone()
            return self._row_to_plugin(conn, row) if row else None

    def get_decrypted_secrets(self, plugin_id: int) -> dict[str, str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT key_name, encrypted_value FROM plugin_secrets WHERE plugin_id = ?",
                (plugin_id,),
            ).fetchall()
        result: dict[str, str] = {}
        for r in rows:
            result[str(r["key_name"])] = decrypt_secret(
                str(r["encrypted_value"]),
                self.master_secret,
            )
        return result

    def record_run(self, plugin_id: int, *, ok: bool) -> None:
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                "UPDATE plugins SET last_run_at = ?, last_run_ok = ? WHERE id = ?",
                (now, int(ok), plugin_id),
            )
