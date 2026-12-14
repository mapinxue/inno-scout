# 系统架构与 PydanticAI

`inno-scout` 采用 **控制面（Control Plane）+ 执行面（Target Runner）+ 插件沙箱（Plugins）** 的分层架构。

## 整体拓扑

```text
Browser (:3000)
   │  HttpOnly Session Cookie
   ▼
inno-scout-web (Next.js 15 App Router, :3000)
   │  Server-side Proxy (/api/[...path])
   │  自动注入 X-Internal-Token + X-Session-Token + 透传 Authorization
   ▼  (Docker 内部网络，8080 绝不对外暴露)
inno-scout Control Plane (FastAPI + Multi-Project Scheduler, :8080)
   ├── AuthService       (PBKDF2-SHA256 + TOTP 2FA + SQLite Sessions)
   ├── ProjectStore      (多项目生命周期 + 行程配置 + 通知配置)
   ├── ProjectPlanner    (PydanticAI Intake / Plan Agents)
   ├── OpenAIAnalyzer    (PydanticAI Patrol Agent + Tool Calling)
   ├── RunnerStore       (远程 Target Runner 注册表与任务派发队列)
   ├── PluginStore       (plugin.md + 加密环境变量 + Python/TS 沙箱)
   ├── StateStore        (SQLite 巡查历史 + 指纹冷却去重)
   └── Notifiers         (飞书交互卡片 / 通用 JSON Webhook)
            ▲
            │ HTTPS 单向出网 (Heartbeat / Poll Tasks / Report Observations)
            │
   ┌────────┴─────────┐
   │  Target Runner   │ (部署在目标内网 / VPC / K8s，无需入站端口)
   └──────────────────┘
```

## PydanticAI 底层驱动

项目底层所有 AI 能力均由 **PydanticAI** 驱动（统一模型工厂位于 `src/inno_scout/ai/factory.py`）：

1. **巡查研判 Agent（`src/inno_scout/analyzer/llm.py`）**
   - 使用 `Agent[PatrolDeps, _LLMReportPayload]`，强制输出符合 Pydantic Schema 的 `PatrolReport`，校验不通过时自动触发 `retries=2` 让模型自我修正；
   - 挂载 `@agent.tool` 工具（`get_failed_observations`、`get_service_observations`），支持跨健康与安全维度关联排查。
2. **信息索取 & 行程定制 Agent（`src/inno_scout/projects/planner.py`）**
   - **Intake Agent**：分析管理员描述的项目目标，动态生成结构化表单（`IntakeField[]`）；
   - **Plan Agent**：结合用户填写的信息，自动定制值守周期、巡查任务、长期输出规范与可执行的 `PatrolConfig`。

## 多项目无人值守调度

控制面后台循环每 15 秒扫描 SQLite 中 `status = 'active'` 且到达 `next_run_at` 的项目：
- 若项目未绑定远程 Runner（`runner_id = NULL`）：控制面本地并发采集并直接执行 PydanticAI 研判；
- 若项目绑定了远程 Runner：控制面向 `runner_tasks` 入队任务，待内网 Runner 拉取执行并上报 `Observation[]` 后，由控制面完成 AI 研判、SQLite 入库与告警分发。
