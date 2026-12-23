from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

from inno_scout.analyzer.base import BaseAnalyzer

if TYPE_CHECKING:
    from inno_scout.knowledge import KnowledgeStore
    from inno_scout.plugins import PluginStore
from inno_scout.collectors.base import BaseCollector
from inno_scout.config import PatrolConfig
from inno_scout.models import Finding, Observation, PatrolReport
from inno_scout.notifiers.base import BaseNotifier
from inno_scout.state.store import StateStore


@dataclass
class PatrolOutcome:
    observations: list[Observation]
    report: PatrolReport
    notified_findings: list[Finding]
    suppressed_count: int
    notification_errors: list[str]


class PatrolRunner:
    """核心巡查编排引擎：并发采集 -> AI 研判 -> 去重冷却 -> 通知分发。"""

    def __init__(
        self,
        collectors: list[BaseCollector],
        analyzer: BaseAnalyzer,
        state_store: StateStore,
        notifiers: list[BaseNotifier],
    ) -> None:
        self.collectors = collectors
        self.analyzer = analyzer
        self.state_store = state_store
        self.notifiers = notifiers

    async def collect_all(self, config: PatrolConfig) -> list[Observation]:
        tasks = [
            collector.collect(target, config.defaults)
            for target in config.services
            for collector in self.collectors
        ]
        if not tasks:
            return []
        results = await asyncio.gather(*tasks)
        observations: list[Observation] = []
        for batch in results:
            observations.extend(batch)
        return observations

    async def run_once(
        self,
        config: PatrolConfig,
        *,
        dry_run: bool = False,
        notify_on_ok: bool = False,
        project_id: int | None = None,
        extra_context: str = "",
        knowledge_store: KnowledgeStore | None = None,
        knowledge_mounts: list[str] | None = None,
        plugin_store: PluginStore | None = None,
        plugin_mounts: list[int] | None = None,
    ) -> PatrolOutcome:
        observations = await self.collect_all(config)
        return await self.process_observations(
            config,
            observations,
            dry_run=dry_run,
            notify_on_ok=notify_on_ok,
            project_id=project_id,
            extra_context=extra_context,
            knowledge_store=knowledge_store,
            knowledge_mounts=knowledge_mounts,
            plugin_store=plugin_store,
            plugin_mounts=plugin_mounts,
        )

    async def process_observations(
        self,
        config: PatrolConfig,
        observations: list[Observation],
        *,
        dry_run: bool = False,
        notify_on_ok: bool = False,
        project_id: int | None = None,
        extra_context: str = "",
        knowledge_store: KnowledgeStore | None = None,
        knowledge_mounts: list[str] | None = None,
        plugin_store: PluginStore | None = None,
        plugin_mounts: list[int] | None = None,
    ) -> PatrolOutcome:
        analyze_kwargs: dict[str, object] = {}
        if (extra_context or "").strip():
            analyze_kwargs["extra_context"] = extra_context
        if knowledge_store is not None and knowledge_mounts:
            analyze_kwargs["knowledge_store"] = knowledge_store
            analyze_kwargs["knowledge_mounts"] = knowledge_mounts
        if plugin_store is not None and plugin_mounts:
            analyze_kwargs["plugin_store"] = plugin_store
            analyze_kwargs["plugin_mounts"] = plugin_mounts
        report = await self.analyzer.analyze(
            config.patrol_name,
            observations,
            **analyze_kwargs,  # type: ignore[arg-type]
        )
        self.state_store.record_run(report, observations, project_id=project_id)

        actionable = report.actionable_findings
        alertable = self.state_store.filter_alertable_findings(
            actionable,
            cooldown_minutes=config.defaults.cooldown_minutes,
        )
        suppressed_count = len(actionable) - len(alertable)

        should_notify = (bool(alertable) or notify_on_ok) and not dry_run
        notification_errors: list[str] = []
        notified_findings: list[Finding] = []

        if should_notify and self.notifiers:
            for notifier in self.notifiers:
                try:
                    await notifier.send(report, alertable)
                except Exception as exc:
                    notification_errors.append(f"{notifier.name}: {exc}")

            if len(notification_errors) < len(self.notifiers) and alertable:
                self.state_store.mark_notified(alertable)
                notified_findings = alertable

        return PatrolOutcome(
            observations=observations,
            report=report,
            notified_findings=notified_findings,
            suppressed_count=suppressed_count,
            notification_errors=notification_errors,
        )
