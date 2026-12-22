# 系统架构与 PydanticAI

`inno-scout` 采用 **控制面（Control Plane）+ 统一 Project 模型（Projects）+ 多引擎沙箱队列（Sandbox Queue）+ 执行面（Target Runner）+ 插件（Plugins）** 的分层架构。知识挂载、执行引擎选择与沙箱排队全部统一在 **Projects** 中，不再有独立的知识库实体或合同审查模块。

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
   ├── ProjectStore      (多项目生命周期 + 行程配置 + 通知配置 + runtime_engine + knowledge_mounts)
   ├── ProjectPlanner    (PydanticAI Intake / Plan Agents)
   ├── OpenAIAnalyzer    (PydanticAI Patrol Agent + Tool Calling)
   ├── RunnerStore       (远程 Target Runner 注册表与任务派发队列)
   ├── PluginStore       (plugin.md + 加密环境变量 + Python/TS 沙箱)
   ├── KnowledgeStore    (<data_dir>/knowledge 纯文件夹 + .md 笔记 + 挂载解析 resolve_mounts)
   ├── KnowledgeExtractor (docx/pdf/文本提取 + PydanticAI 蒸馏 + 确定性兜底)
   ├── ProjectSandboxScheduler (FIFO 队列 + X 个沙箱槽位，SANDBOX_MAX_CONCURRENT，默认 2)
   ├── ProjectSandboxExecutor  (docker 一次性沙箱容器 / process 进程内执行)
   ├── Engines           (builtin PydanticAI / codex CLI / claude_code CLI + probe)
   ├── StateStore        (SQLite 巡查历史 + 指纹冷却去重)
   └── Notifiers         (飞书交互卡片 / 通用 JSON Webhook)
            ▲
            │ ① docker.sock + 共享 scout_data 卷：每任务一次性沙箱容器
            │    （inno-scout project-sandbox --request ... --result ... --data-root /app/data）
            │ ② Docker 不可用（SANDBOX_MODE=process/auto 兜底）→ 进程内 execute_project_analysis()
            │
   ┌────────┴──────────┐
   │ Sandbox Container │ (SANDBOX_MODE=auto|docker，最多 X 个并发，槽位 sandbox-1..X)
   └───────────────────┘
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

- 若项目未绑定远程 Runner（`runner_id = NULL`）：控制面本地并发采集观测，然后为项目构造 `ProjectSandboxRequest`，入队 `ProjectSandboxScheduler`，在空闲槽位上按 `runtime_engine` 执行研判；
- 若项目绑定了远程 Runner：控制面向 `runner_tasks` 入队任务，待内网 Runner 拉取执行并上报 `Observation[]` 后，由控制面完成 AI 研判、SQLite 入库与告警分发。

## 知识管理（Obsidian 风格 Markdown 知识库）

知识管理模块位于 `src/inno_scout/knowledge/`，API 挂在 `/api/knowledge/*`，为 **Projects** 提供可挂载的企业知识（所有知识挂载都在项目内完成，没有独立的知识库实体）：

- **`KnowledgeStore`**（`knowledge/store.py`）：以 `<data_dir>/knowledge/`（`STATE_DB_PATH` 同级的 `knowledge/` 目录）为根，直接维护纯文件夹树 + `.md` 笔记，不引入“知识库”实体或数据库表；元数据保存在 YAML frontmatter（`title` / `summary` / `tags` / `source_filename` / `ai_extracted` / `updated_at`）。所有路径经过严格相对路径守卫并采用原子写入。
- **`KnowledgeExtractor`**（`knowledge/extractor.py`）：提取 `.docx` / `.pdf` / 文本材料，优先通过 PydanticAI Agent 蒸馏为结构化 Markdown；`MOCK_AI=true`、未配置 `LLM_API_KEY`、显式 `use_ai=false` 或模型失败时回退到 `deterministic_markdown()`，已有笔记也可通过 `refine_markdown()` 做 AI 再蒸馏。
- **挂载注入**：项目通过 `ProjectRecord.knowledge_mounts`（例如 `ops/servers`、`sops`、`templates` 文件夹递归或单个 `.md`）引用笔记，`resolve_mounts()` 按挂载顺序去重、跳过缺失路径，并按默认 24000 字符预算生成 `### [Knowledge: path]` 上下文块：
  - 巡查规划：注入 `ProjectPlanner` 的 Intake / Plan Agents；
  - 巡查研判：作为 `knowledge_context` 注入 `ProjectSandboxRequest`，`builtin` 引擎传给 `OpenAIAnalyzer` 的 `extra_context`（经 `PatrolRunner`），`codex` / `claude_code` 引擎写入沙箱工作区 `KNOWLEDGE.md` 并追加到 Codex 内联 prompt。

完整说明见 [知识管理（Obsidian 风格 Markdown 知识库）](./knowledge.md)。

## 多引擎与有界并发沙箱队列

项目巡查的执行引擎与沙箱队列统一在 `src/inno_scout/projects/sandbox.py` 与 `src/inno_scout/engines/` 中实现：

- **三种引擎**（项目级 `runtime_engine`）：
  - `builtin`（默认）：PydanticAI 巡查分析器 `OpenAIAnalyzer`；未配置 `LLM_API_KEY` 或 `MOCK_AI=true` 时使用规则分析器 `MockAnalyzer`。
  - `codex`：无头调用 Codex CLI（`codex exec --json`）。
  - `claude_code`：无头调用 Claude Code CLI（`claude -p --bare`）。
  - CLI 引擎失败或 `MOCK_AI=true` 时自动回退到内置分析器。
- **有界并发 FIFO 队列**：`ProjectSandboxScheduler` 创建 `X = SANDBOX_MAX_CONCURRENT`（默认 2）个槽位 worker（`sandbox-1 … sandbox-X`），按 FIFO 顺序执行项目巡查任务；队列状态可通过 `GET /api/sandbox/queue` 查看，引擎探测通过 `GET /api/engines` 获取。
- **每任务一次性沙箱容器**：`ProjectSandboxExecutor` 在 `SANDBOX_MODE=auto|docker` 且 Docker 可用时，通过 `docker.sock` 启动一次性容器执行 `inno-scout project-sandbox --request ... --result ... --data-root /app/data`，挂载共享 `scout_data` 卷（`SANDBOX_VOLUME` 留空时自动从 `/proc/self/mountinfo` 探测 `/app/data` 挂载卷），超时后强制清理；Docker 不可用时退化到进程内 `execute_project_analysis()`。

更完整的设计与配置说明见 [多引擎与沙箱队列](./sandbox-engines.md)。
