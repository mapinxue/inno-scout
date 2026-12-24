from __future__ import annotations

import base64
import time
from pathlib import Path
from typing import Any

import pytest

from inno_scout.config import AppSettings
from inno_scout.projects.sessions import _safe_filename


def _make_app(tmp_path: Path, *, internal_token: str = "") -> Any:
    from inno_scout.web import create_app

    settings = AppSettings(
        state_db_path=tmp_path / "sessions.db",
        internal_api_token=internal_token,
        admin_username="admin",
        admin_password="pw",
        mock_ai=True,
        sandbox_mode="process",
        sandbox_max_concurrent=2,
    )
    return create_app(
        config_path=Path("config/targets.example.yaml"),
        interval_minutes=15,
        mock_ai=True,
        enable_scheduler=False,
        settings=settings,
    )


def _login(client: Any, internal_token: str = "") -> dict[str, str]:
    headers = {"X-Internal-Token": internal_token} if internal_token else {}
    resp = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "pw"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    session_headers = {"X-Session-Token": resp.json()["session_token"]}
    if internal_token:
        session_headers["X-Internal-Token"] = internal_token
    return session_headers


def _create_standby_project(
    client: Any, headers: dict[str, str], tmp_path: Path, *, knowledge_mounts=None
) -> tuple[int, str]:
    """创建守候项目并可选挂载一份知识文档，返回 (project_id, standby_key)。"""
    resp = client.post(
        "/api/projects",
        json={
            "name": "守候会话项目",
            "goal": "根据输入材料产出分析报告",
            "execution_mode": "standby",
            "knowledge_mounts": knowledge_mounts or [],
        },
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return body["project"]["id"], body["standby_api_key"]


# ---------------------------------------------------------------------------
# Filename sanitation
# ---------------------------------------------------------------------------


def test_safe_filename_sanitizes_and_rejects_traversal() -> None:
    assert _safe_filename("../../report.md") == "report.md"
    assert _safe_filename("C:\\temp\\分析报告.docx") == "分析报告.docx"
    assert _safe_filename("a b.txt") == "a_b.txt"
    assert _safe_filename("a b/c.txt") == "c.txt"
    for bad in ("", ".", "..", ".hidden", "a\x00b", "/"):
        with pytest.raises(ValueError):
            _safe_filename(bad)


# ---------------------------------------------------------------------------
# JSON invoke: text + base64 file -> session + downloadable artifact
# ---------------------------------------------------------------------------


def test_invoke_json_with_file_returns_session_and_downloadable_artifact(
    tmp_path: Path,
) -> None:
    from fastapi.testclient import TestClient

    app = _make_app(tmp_path)
    with TestClient(app) as client:
        headers = _login(client)
        pid, key = _create_standby_project(client, headers, tmp_path)
        auth = {"Authorization": f"Bearer {key}"}
        content = "# 告警记录\n\nCPU 使用率 99%，疑似死循环。\n"
        resp = client.post(
            f"/api/projects/{pid}/invoke",
            json={
                "input": "请分析这份告警记录",
                "payload": {"host": "web-01"},
                "files": [
                    {
                        "filename": "alarm.md",
                        "content_base64": base64.b64encode(content.encode()).decode(),
                        "content_type": "text/markdown",
                    }
                ],
            },
            headers=auth,
        )
        assert resp.status_code == 200, resp.text
        result = resp.json()
        assert result["ok"] is True
        assert result["project_id"] == pid
        assert result["status"] == "completed"
        assert result["engine_used"] == "builtin"
        session_id = result["session_id"]
        assert session_id.startswith("sess_")
        assert result["text"] == result["output"]
        assert "请分析这份告警记录" in result["text"]
        assert result["artifacts"], "mock 模式也应产出可下载附件"
        artifact = result["artifacts"][0]
        assert artifact["filename"] == "result.md"
        assert artifact["download_url"] == (
            f"/api/projects/{pid}/sessions/{session_id}/artifacts/result.md"
        )
        assert artifact["size_bytes"] > 0
        assert len(artifact["sha256"]) == 64

        session = result["session"]
        assert session["session_id"] == session_id
        assert [m["role"] for m in session["messages"]] == ["user", "assistant"]
        assert [f["filename"] for f in session["input_files"]] == ["alarm.md"]

        # 下载附件（仅 Bearer isk_ 密钥）
        dl = client.get(artifact["download_url"], headers=auth)
        assert dl.status_code == 200, dl.text
        assert "请分析这份告警记录" in dl.text
        assert "alarm.md" in dl.text
        disposition = dl.headers.get("content-disposition", "")
        assert "attachment" in disposition.lower()
        assert "result.md" in disposition

        # 会话可通过列表与详情接口查询
        listed = client.get(f"/api/projects/{pid}/sessions", headers=auth)
        assert listed.status_code == 200
        assert any(s["session_id"] == session_id for s in listed.json()["sessions"])

        detail = client.get(f"/api/projects/{pid}/sessions/{session_id}", headers=auth)
        assert detail.status_code == 200
        assert detail.json()["session"]["status"] == "completed"


# ---------------------------------------------------------------------------
# Multipart invoke: text + uploaded file
# ---------------------------------------------------------------------------


def test_invoke_multipart_with_uploaded_file(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    app = _make_app(tmp_path)
    with TestClient(app) as client:
        headers = _login(client)
        pid, key = _create_standby_project(client, headers, tmp_path)
        auth = {"Authorization": f"Bearer {key}"}
        resp = client.post(
            f"/api/projects/{pid}/sessions",
            headers=auth,
            data={"input": "请总结上传的文档", "payload": '{"priority": "high"}'},
            files=[("files", ("notes.txt", b"hello standby session", "text/plain"))],
        )
        assert resp.status_code == 200, resp.text
        result = resp.json()
        session_id = result["session_id"]
        assert result["ok"] is True
        assert result["status"] == "completed"
        assert "请总结上传的文档" in result["text"]
        assert result["artifacts"]
        download_url = result["artifacts"][0]["download_url"]
        assert f"/sessions/{session_id}/artifacts/" in download_url

        session = result["session"]
        assert [f["filename"] for f in session["input_files"]] == ["notes.txt"]
        assert session["input_files"][0]["size_bytes"] == len(b"hello standby session")

        dl = client.get(download_url, headers=auth)
        assert dl.status_code == 200, dl.text
        assert "notes.txt" in dl.text


# ---------------------------------------------------------------------------
# Async mode: 202 + poll until completed
# ---------------------------------------------------------------------------


def test_async_mode_returns_202_and_poll_until_completed(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    app = _make_app(tmp_path)
    with TestClient(app) as client:
        headers = _login(client)
        pid, key = _create_standby_project(client, headers, tmp_path)
        auth = {"Authorization": f"Bearer {key}"}
        resp = client.post(
            f"/api/projects/{pid}/invoke",
            json={"input": "后台异步处理这条请求", "async_mode": True},
            headers=auth,
        )
        assert resp.status_code == 202, resp.text
        body = resp.json()
        assert body["ok"] is True
        assert body["status"] == "queued"
        session_id = body["session_id"]
        assert body["poll_url"] == f"/api/projects/{pid}/sessions/{session_id}"

        session: dict[str, Any] | None = None
        deadline = time.time() + 10
        while time.time() < deadline:
            polled = client.get(body["poll_url"], headers=auth)
            assert polled.status_code == 200, polled.text
            session = polled.json()["session"]
            if session is not None and session["status"] in {"completed", "failed"}:
                break
            time.sleep(0.05)
        assert session is not None
        assert session["status"] == "completed", session
        assert session["artifacts"]
        dl = client.get(session["artifacts"][0]["download_url"], headers=auth)
        assert dl.status_code == 200
        assert "后台异步处理这条请求" in dl.text


# ---------------------------------------------------------------------------
# Multi-turn follow-up messages
# ---------------------------------------------------------------------------


def test_follow_up_message_appends_to_session_history(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    app = _make_app(tmp_path)
    with TestClient(app) as client:
        headers = _login(client)
        pid, key = _create_standby_project(client, headers, tmp_path)
        auth = {"Authorization": f"Bearer {key}"}
        first = client.post(
            f"/api/projects/{pid}/invoke",
            json={"input": "第一轮：列出异常服务"},
            headers=auth,
        )
        assert first.status_code == 200, first.text
        session_id = first.json()["session_id"]

        second = client.post(
            f"/api/projects/{pid}/sessions/{session_id}/messages",
            json={"input": "第二轮：给出修复建议"},
            headers=auth,
        )
        assert second.status_code == 200, second.text
        result = second.json()
        assert result["session_id"] == session_id
        assert "第二轮：给出修复建议" in result["text"]
        messages = result["session"]["messages"]
        assert [m["role"] for m in messages] == ["user", "assistant", "user", "assistant"]
        assert messages[2]["text"] == "第二轮：给出修复建议"

        # 多轮之后仍只有一个历史会话，且附件可下载
        listed = client.get(f"/api/projects/{pid}/sessions", headers=auth)
        assert len(listed.json()["sessions"]) == 1
        dl = client.get(result["artifacts"][0]["download_url"], headers=auth)
        assert dl.status_code == 200
        assert "第二轮：给出修复建议" in dl.text


# ---------------------------------------------------------------------------
# Auth + traversal protection
# ---------------------------------------------------------------------------


def test_session_endpoints_reject_unauthorized_and_traversal(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    app = _make_app(tmp_path)
    with TestClient(app) as client:
        headers = _login(client)
        pid, key = _create_standby_project(client, headers, tmp_path)
        auth = {"Authorization": f"Bearer {key}"}
        created = client.post(
            f"/api/projects/{pid}/invoke",
            json={"input": "生成附件"},
            headers=auth,
        )
        assert created.status_code == 200, created.text
        session_id = created.json()["session_id"]

        # 缺少密钥 -> 401（所有会话接口）
        assert client.get(f"/api/projects/{pid}/sessions").status_code == 401
        assert client.get(f"/api/projects/{pid}/sessions/{session_id}").status_code == 401
        assert (
            client.post(
                f"/api/projects/{pid}/invoke", json={"input": "x"}
            ).status_code
            == 401
        )
        assert (
            client.post(
                f"/api/projects/{pid}/sessions/{session_id}/messages",
                json={"input": "x"},
            ).status_code
            == 401
        )
        assert (
            client.get(
                f"/api/projects/{pid}/sessions/{session_id}/artifacts/result.md"
            ).status_code
            == 401
        )

        # 错误密钥 -> 401
        wrong = {"Authorization": "Bearer isk_" + "0" * 48}
        assert client.get(f"/api/projects/{pid}/sessions", headers=wrong).status_code == 401
        assert (
            client.get(
                f"/api/projects/{pid}/sessions/{session_id}/artifacts/result.md",
                headers=wrong,
            ).status_code
            == 401
        )

        # 路径穿越 -> 400 / 404
        encoded = client.get(
            f"/api/projects/{pid}/sessions/{session_id}/artifacts/%2e%2e%2fsecret",
            headers=auth,
        )
        assert encoded.status_code in (400, 404)
        dotted = client.get(
            f"/api/projects/{pid}/sessions/{session_id}/artifacts/..%5Csecret",
            headers=auth,
        )
        assert dotted.status_code in (400, 404)
        # 不存在的附件 -> 404
        missing = client.get(
            f"/api/projects/{pid}/sessions/{session_id}/artifacts/nope.md",
            headers=auth,
        )
        assert missing.status_code == 404

        # 巡查模式项目 -> 400（带合法会话）
        patrol = client.post(
            "/api/projects", json={"name": "巡查项目"}, headers=headers
        )
        patrol_id = patrol.json()["project"]["id"]
        assert (
            client.get(f"/api/projects/{patrol_id}/sessions", headers=headers).status_code
            == 400
        )


def test_session_endpoints_bypass_internal_token_middleware_with_bearer(
    tmp_path: Path,
) -> None:
    from fastapi.testclient import TestClient

    internal = "internal-secret-token"
    app = _make_app(tmp_path, internal_token=internal)
    with TestClient(app) as client:
        headers = _login(client, internal_token=internal)
        pid, key = _create_standby_project(client, headers, tmp_path)
        auth = {"Authorization": f"Bearer {key}"}

        resp = client.post(
            f"/api/projects/{pid}/sessions",
            json={"input": "外部集成调用", "files": []},
            headers=auth,
        )
        assert resp.status_code == 200, resp.text
        session_id = resp.json()["session_id"]

        assert (
            client.get(f"/api/projects/{pid}/sessions", headers=auth).status_code == 200
        )
        detail = client.get(f"/api/projects/{pid}/sessions/{session_id}", headers=auth)
        assert detail.status_code == 200
        dl = client.get(
            f"/api/projects/{pid}/sessions/{session_id}/artifacts/result.md",
            headers=auth,
        )
        assert dl.status_code == 200

        # 无效 Bearer 同样绕过中间件，由端点返回 401
        bad = {"Authorization": "Bearer isk_" + "f" * 48}
        assert client.get(f"/api/projects/{pid}/sessions", headers=bad).status_code == 401
