from __future__ import annotations

import time
from urllib.parse import urljoin

import httpx

from inno_scout.collectors.base import BaseCollector
from inno_scout.config import PatrolDefaults, ServiceTarget
from inno_scout.models import CheckCategory, Observation, Severity


class HttpHealthCollector(BaseCollector):
    """HTTP 服务健康巡查：可用性、状态码、响应延迟、可选响应体关键字。"""

    name = "http_health"
    category = CheckCategory.HEALTH

    async def collect(
        self,
        target: ServiceTarget,
        defaults: PatrolDefaults,
    ) -> list[Observation]:
        if not target.health.enabled:
            return []

        url = urljoin(target.base_url.rstrip("/") + "/", target.health.path.lstrip("/"))
        timeout = target.timeout_seconds or defaults.timeout_seconds
        latency_warn_ms = target.health.latency_warn_ms or defaults.latency_warn_ms

        start = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                resp = await client.get(url, headers=target.health.headers)
            elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
        except httpx.HTTPError as exc:
            elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
            return [
                Observation(
                    service=target.name,
                    owner=target.owner,
                    category=CheckCategory.HEALTH,
                    check_name="http_probe",
                    passed=False,
                    severity_hint=Severity.CRITICAL,
                    summary=f"健康探针请求失败: {type(exc).__name__}: {exc}",
                    metrics={"latency_ms": elapsed_ms},
                    details={"url": url, "error": str(exc)},
                )
            ]

        status_ok = resp.status_code in target.health.expected_status
        body_ok = True
        if target.health.expected_body_contains:
            body_ok = target.health.expected_body_contains in resp.text

        latency_ok = elapsed_ms <= latency_warn_ms

        if not status_ok or not body_ok:
            severity = Severity.CRITICAL
            reasons = []
            if not status_ok:
                reasons.append(
                    f"状态码 {resp.status_code} 不在预期 {target.health.expected_status} 内"
                )
            if not body_ok:
                reasons.append(f"响应体未包含关键字 '{target.health.expected_body_contains}'")
            summary = "；".join(reasons)
            passed = False
        elif not latency_ok:
            severity = Severity.WARNING
            summary = f"响应延迟偏高：{elapsed_ms}ms（阈值 {latency_warn_ms}ms）"
            passed = False
        else:
            severity = Severity.OK
            summary = f"健康检查正常（HTTP {resp.status_code}, {elapsed_ms}ms）"
            passed = True

        return [
            Observation(
                service=target.name,
                owner=target.owner,
                category=CheckCategory.HEALTH,
                check_name="http_probe",
                passed=passed,
                severity_hint=severity,
                summary=summary,
                metrics={
                    "status_code": resp.status_code,
                    "latency_ms": elapsed_ms,
                    "latency_warn_ms": latency_warn_ms,
                },
                details={"url": url},
            )
        ]
