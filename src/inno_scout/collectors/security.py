from __future__ import annotations

import asyncio
import socket
import ssl
from datetime import UTC, datetime
from urllib.parse import urljoin, urlparse

import httpx

from inno_scout.collectors.base import BaseCollector
from inno_scout.config import PatrolDefaults, ServiceTarget
from inno_scout.models import CheckCategory, Observation, Severity


def _inspect_tls_cert_sync(host: str, port: int, timeout: float) -> dict[str, object]:
    ctx = ssl.create_default_context()
    with socket.create_connection((host, port), timeout=timeout) as sock:
        with ctx.wrap_socket(sock, server_hostname=host) as ssock:
            cert = ssock.getpeercert()
            tls_version = ssock.version()
    not_after_str = cert.get("notAfter") if cert else None
    if not not_after_str:
        raise ValueError("Certificate missing notAfter field")
    expires_at = datetime.strptime(not_after_str, "%b %d %H:%M:%S %Y %Z").replace(
        tzinfo=UTC
    )
    days_left = (expires_at - datetime.now(UTC)).days
    return {
        "tls_version": tls_version,
        "expires_at": expires_at.isoformat(),
        "days_left": days_left,
    }


class SecurityPostureCollector(BaseCollector):
    """内部服务基础安全巡查：TLS 证书有效期、安全响应头、敏感路径暴露探测。"""

    name = "security_posture"
    category = CheckCategory.SECURITY

    async def collect(
        self,
        target: ServiceTarget,
        defaults: PatrolDefaults,
    ) -> list[Observation]:
        if not target.security.enabled:
            return []

        observations: list[Observation] = []
        timeout = target.timeout_seconds or defaults.timeout_seconds

        if target.security.check_tls:
            observations.append(await self._check_tls(target, defaults, timeout))

        if target.security.check_headers:
            observations.append(await self._check_headers(target, timeout))

        if target.security.sensitive_paths:
            observations.append(await self._check_sensitive_paths(target, timeout))

        return observations

    async def _check_tls(
        self,
        target: ServiceTarget,
        defaults: PatrolDefaults,
        timeout: float,
    ) -> Observation:
        parsed = urlparse(target.base_url)
        if parsed.scheme != "https":
            return Observation(
                service=target.name,
                owner=target.owner,
                category=CheckCategory.SECURITY,
                check_name="tls_certificate",
                passed=False,
                severity_hint=Severity.WARNING,
                summary=f"服务使用非加密协议 {parsed.scheme}://，未启用 HTTPS/TLS",
                details={"base_url": target.base_url},
            )

        host = parsed.hostname or ""
        port = parsed.port or 443
        warn_days = target.security.cert_warn_days or defaults.cert_warn_days

        try:
            info = await asyncio.to_thread(_inspect_tls_cert_sync, host, port, timeout)
        except Exception as exc:
            return Observation(
                service=target.name,
                owner=target.owner,
                category=CheckCategory.SECURITY,
                check_name="tls_certificate",
                passed=False,
                severity_hint=Severity.CRITICAL,
                summary=f"TLS 握手或证书校验失败: {type(exc).__name__}: {exc}",
                details={"host": host, "port": port, "error": str(exc)},
            )

        days_left = int(info["days_left"])
        if days_left <= 0:
            severity, passed = Severity.CRITICAL, False
            summary = f"TLS 证书已过期（{days_left} 天）"
        elif days_left <= warn_days:
            severity, passed = Severity.WARNING, False
            summary = f"TLS 证书即将过期，剩余 {days_left} 天（阈值 {warn_days} 天）"
        else:
            severity, passed = Severity.OK, True
            summary = f"TLS 证书正常（{info['tls_version']}，剩余 {days_left} 天）"

        return Observation(
            service=target.name,
            owner=target.owner,
            category=CheckCategory.SECURITY,
            check_name="tls_certificate",
            passed=passed,
            severity_hint=severity,
            summary=summary,
            metrics={"days_left": days_left, "warn_days": warn_days},
            details=info,
        )

    async def _check_headers(self, target: ServiceTarget, timeout: float) -> Observation:
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                resp = await client.get(target.base_url)
        except httpx.HTTPError as exc:
            return Observation(
                service=target.name,
                owner=target.owner,
                category=CheckCategory.SECURITY,
                check_name="security_headers",
                passed=False,
                severity_hint=Severity.WARNING,
                summary=f"无法获取响应头进行安全检查: {type(exc).__name__}",
                details={"base_url": target.base_url, "error": str(exc)},
            )

        present = {k.lower() for k in resp.headers.keys()}
        missing = [h for h in target.security.required_headers if h.lower() not in present]

        if missing:
            return Observation(
                service=target.name,
                owner=target.owner,
                category=CheckCategory.SECURITY,
                check_name="security_headers",
                passed=False,
                severity_hint=Severity.INFO,
                summary=f"缺少推荐安全响应头: {', '.join(missing)}",
                details={"missing_headers": missing, "url": target.base_url},
            )

        return Observation(
            service=target.name,
            owner=target.owner,
            category=CheckCategory.SECURITY,
            check_name="security_headers",
            passed=True,
            severity_hint=Severity.OK,
            summary="推荐安全响应头配置完整",
            details={"checked_headers": target.security.required_headers},
        )

    async def _check_sensitive_paths(self, target: ServiceTarget, timeout: float) -> Observation:
        exposed: list[dict[str, object]] = []
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            for path in target.security.sensitive_paths:
                url = urljoin(target.base_url.rstrip("/") + "/", path.lstrip("/"))
                try:
                    resp = await client.get(url)
                    if resp.status_code == 200:
                        exposed.append({"path": path, "status_code": resp.status_code})
                except httpx.HTTPError:
                    continue

        if exposed:
            paths_str = ", ".join(str(item["path"]) for item in exposed)
            return Observation(
                service=target.name,
                owner=target.owner,
                category=CheckCategory.SECURITY,
                check_name="sensitive_path_exposure",
                passed=False,
                severity_hint=Severity.CRITICAL,
                summary=f"检测到疑似未鉴权暴露的敏感路径: {paths_str}",
                details={"exposed": exposed},
            )

        return Observation(
            service=target.name,
            owner=target.owner,
            category=CheckCategory.SECURITY,
            check_name="sensitive_path_exposure",
            passed=True,
            severity_hint=Severity.OK,
            summary=f"敏感路径探测正常（共检查 {len(target.security.sensitive_paths)} 个路径）",
            details={"checked_paths": target.security.sensitive_paths},
        )
