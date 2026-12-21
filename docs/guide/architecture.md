# 系统架构与 PydanticAI

`inno-scout` 采用 **控制面（Control Plane）+ 执行面（Target Runner）+ 插件沙箱（Plugins）+ 合同审查（Contract Review）** 的分层架构。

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
   ├── KnowledgeStore    (<data_dir>/knowledge 纯文件夹 + .md 笔记 + 挂载解析 resolve_mounts)
   ├── KnowledgeExtractor (docx/pdf/文本提取 + PydanticAI 蒸馏 + 确定性兜底)
   ├── ContractStore     (contract_reviews / contract_audit_log + .data/contracts 制品)
   ├── ContractReviewService (解析 → Runtime → 确定性锚点校验 → 报告/Word 批注 → 回调)
   ├── ReviewScheduler   (FIFO 队列 + X 个沙箱槽位，CONTRACT_MAX_CONCURRENT，默认 2)
   ├── Contract Runtimes (BuiltinContractRuntime / ExternalCliContractRuntime + engines/ CLI 适配)
   ├── StateStore        (SQLite 巡查历史 + 指纹冷却去重)
   └── Notifiers         (飞书交互卡片 / 通用 JSON Webhook)
            ▲
            │ ① docker.sock + 共享 scout_data 卷：每任务一次性沙箱容器
            │    （inno-scout contract-sandbox --request ... --result ...）
            │ ② Docker 不可用（CONTRACT_SANDBOX_MODE=process/auto 兜底）→ 进程内 compute_review()
            │
   ┌────────┴──────────┐
   │ Sandbox Container │ (CONTRACT_SANDBOX_MODE=auto|docker，最多 X 个并发)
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
- 若项目未绑定远程 Runner（`runner_id = NULL`）：控制面本地并发采集并直接执行 PydanticAI 研判；
- 若项目绑定了远程 Runner：控制面向 `runner_tasks` 入队任务，待内网 Runner 拉取执行并上报 `Observation[]` 后，由控制面完成 AI 研判、SQLite 入库与告警分发。

## 知识管理（Obsidian 风格 Markdown 知识库）

知识管理模块位于 `src/inno_scout/knowledge/`，API 挂在 `/api/knowledge/*`，为项目巡查与合同审查提供可挂载的企业知识：

- **`KnowledgeStore`**（`knowledge/store.py`）：以 `<data_dir>/knowledge/`（`STATE_DB_PATH` 同级的 `knowledge/` 目录）为根，直接维护纯文件夹树 + `.md` 笔记，不引入“知识库”实体或数据库表；元数据保存在 YAML frontmatter（`title` / `summary` / `tags` / `source_filename` / `ai_extracted` / `updated_at`）。所有路径经过严格相对路径守卫并采用原子写入。
- **`KnowledgeExtractor`**（`knowledge/extractor.py`）：提取 `.docx` / `.pdf` / 文本材料，优先通过 PydanticAI Agent 蒸馏为结构化 Markdown；`MOCK_AI=true`、未配置 `LLM_API_KEY`、显式 `use_ai=false` 或模型失败时回退到 `deterministic_markdown()`，已有笔记也可通过 `refine_markdown()` 做 AI 再蒸馏。
- **挂载注入**：项目与合同审查都通过 `knowledge_mounts`（文件夹递归或单个 `.md`）引用笔记，`resolve_mounts()` 按挂载顺序去重、跳过缺失路径，并按默认 24000 字符预算生成 `### [Knowledge: path]` 上下文块：
  - 巡查项目：注入 `ProjectPlanner` 的 Intake / Plan Agents，以及 `OpenAIAnalyzer` 研判（经 `PatrolRunner` 的 `extra_context`）；
  - 合同审查：注入 `BuiltinContractRuntime` 的分诊/专家/仲裁 prompt，以及 `ExternalCliContractRuntime` 的沙箱工作区 `KNOWLEDGE.md` 与 Codex 内联 prompt，沙箱任务请求同样携带已解析的 `knowledge_context`。

完整说明见 [知识管理（Obsidian 风格 Markdown 知识库）](./knowledge.md)。

## 合同审查智能体（Contract Review）

合同审查是控制面内的独立模块，入口位于 Web 控制台左侧「合同审查」，API 挂在 `/api/contracts/*`：

- **确定性解析与锚点**（`src/inno_scout/contracts/parser.py`、`anchors.py`）：`.docx` / `.pdf` / 文本被解析为段落锚点（`P-xxx`）、表格（`T-xxx`）、章节树（`C-xxx`）与术语定义；所有风险条目必须通过 `paragraph_id + exact_quote` 锚点校验，未通过的候选进入 `rejected_risks`。
- **可插拔 Runtime**（`contracts/runtime/`）：
  - `builtin`（默认）：`BuiltinContractRuntime`，PydanticAI 分诊 → 3 个专家 Agent 并行（工具：`search_clauses` / `read_clause` / `cross_reference` / `lookup_playbook` / `check_definitions`）→ 仲裁 → 代码锚点校验；无 `LLM_API_KEY` 或 `MOCK_AI=true` 时降级为确定性规则引擎。
  - `codex` / `claude_code`：`ExternalCliContractRuntime`，经 `src/inno_scout/engines/` 的无头 CLI 适配层（`codex exec --json`、`claude -p --bare`）执行，复用 CLI 自身配置的自定义模型网关。
- **有界并发沙箱队列**（`contracts/scheduler.py`、`service.py`、`sandbox_job.py`）：`ReviewScheduler` 维护 FIFO 队列与 X 个槽位 worker（`sandbox-1 … sandbox-X`，X = `CONTRACT_MAX_CONCURRENT`，默认 2）；`auto`/`docker` 模式下每个任务通过 `docker.sock` 启动一次性沙箱容器执行 `inno-scout contract-sandbox`，容器挂载共享 `scout_data` 卷读写请求/结果与原件，超时后强制清理；Docker 不可用时退化为进程内 `compute_review()`。
- **持久化与交付**（`contracts/store.py`、`report.py`）：`contract_reviews` / `contract_audit_log` 两张表 + `.data/contracts/review-XXXX/` 制品目录；交付物包括 `report.md`、`report.json`、`index.json` 与带 Word 批注（comment）的 `annotated.docx`，并支持 `callback_url` 完成回调与 `Bearer CONTRACT_WEBHOOK_TOKEN` 外部触发。

更完整的设计与落地说明见 [合同审查智能体架构设计](./contract-review-architecture.md) 与 [合同审查智能体 v1 实现说明](./contract-review-implementation.md)。
