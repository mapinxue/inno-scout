# 合同审查智能体架构设计

本文档沉淀 `inno-scout` 集成 **合同审查智能体（Contract Review Agent）** 的核心架构结论、Runtime 选型对比与分层设计，作为后续实现与演进的统一基准。

## 一、核心结论：为什么不是“纯 LLM”，也不是只能用 Claude Code / Codex

**不能采用“将合同全文塞入单次 Prompt 调一次 LLM”的纯 LLM 跑法**，原因在于真实企业合同场景存在以下硬约束：

1. **长文档与跨条款依赖**：30~80 页合同极易截断或遗漏细节，且大量条款存在交叉引用（例如“第 12.3 条赔偿上限引用第 4.2 条定义”）。
2. **Playbook 规则遵从度**：企业法务通常有 20+ 条红线、兜底条款与立场要求，单次 Prompt 容易遗忘规则或产生产出漂移。
3. **确定性锚点与交付**：回写 `.docx` 批注或修订建议时，必须精准锚定到真实段落 ID 和原文引用，不能依赖模型自由发挥。

但 **Agent Runtime ≠ 只有 Claude Code / Codex**。Agent Runtime 的本质是 **“循环推理 + 工具调用 + 状态/上下文管理 + 确定性校验”** 的执行引擎。在 `inno-scout` 中，存在两条可行的 Agent Runtime 路线：

| 维度 | 路线 A：自建领域 Agent Runtime（基于项目现有 PydanticAI） | 路线 B：接入外部 Coding Agent Runtime（Claude Agent SDK / Codex SDK） |
| :--- | :--- | :--- |
| **执行方式** | **确定性编排 + 多专家 Agent + 工具闭环**（查条款、跨条款跳转、查 Playbook、复核定义、写批注） | 将合同原件 + `PLAYBOOK.md` + `docx` 脚本放入隔离沙箱目录，由外部 Agent 自主读文件、跑脚本、改文档 |
| **模型切换与兼容** | **原生解耦**（任意 OpenAI/Anthropic 兼容模型均可运行，对模型特性无隐式假设） | **可通过配置文件/环境变量规避官方绑定**（如 Claude 的 `settings.json` / `ANTHROPIC_BASE_URL`，Codex 的 `config.toml` / `model_provider` 接入 DeepSeek、LiteLLM、OpenRouter 或私有模型），但需关注第三方接口对 Tool Calling / Responses API / Prompt Caching 的兼容度 |
| **可控性 / 审计** | 极高（条款覆盖率、工具调用轨迹、JSON Schema 100% 受控，Token 消耗可预期） | 中（自主性强，但多轮探索步骤不可完全预测、单次 Token 波动较大） |
| **适用场景** | 标准化/高频企业合同审查、严格按公司 Playbook 逐项过检、审批流快速回调 | 复杂非标合同深度博弈、多份附件交叉核对、复杂 Word XML 直接重写 |

> **关于外部 Runtime 规避模型绑定的说明**：
> - **Claude Code / Claude Agent SDK**：可通过 `~/.claude/settings.json` 或注入环境变量 `ANTHROPIC_BASE_URL`、`ANTHROPIC_AUTH_TOKEN`、`ANTHROPIC_MODEL`，直接指向 DeepSeek 官方 Anthropic 兼容端点（`https://api.deepseek.com/anthropic`）、LiteLLM、OpenRouter、Bedrock/Vertex 等。
> - **Codex CLI / Codex SDK**：可通过 `~/.codex/config.toml` 自定义 `model_providers`（指定 `base_url`、`env_key`、`wire_api`）或环境变量，接入任意兼容 OpenAI 协议的模型服务。
> - 因此，路线 A 与路线 B 的核心差异不在于“能否换模型”，而在于 **“确定性可控编排（低成本、强审计）” vs “开放式沙箱自主执行（高上限、强文件操作）”**。
>
> **v1 落地形态**：路线 B 以 CLI 无头适配器实现（`codex exec --json`、`claude -p --bare`），未引入官方 SDK；模型网关沿用 CLI 自身配置或 `ANTHROPIC_*` 环境变量。

### 最终架构决策：控制面与执行引擎解耦

在 `inno-scout` 中定义统一的 **`BaseContractRuntime` 抽象层**，让控制面与执行引擎彻底解耦：

- **默认内置路线 A（PydanticAI Multi-Agent + Tools Runtime）**：开箱即用，复用项目现有的 DeepSeek / 任意 OpenAI 兼容模型；
- **可插拔路线 B（Claude Agent SDK / Codex SDK Adapter）**：项目级开关，需要深度自主审查或复杂文档改写时一键切换，共享同一套前端工作台、Playbook、审批流 Webhook 与飞书通知。

---

## 二、整体分层架构（绑定 `inno-scout`）

```text
┌──────────────────────────────────────────────────────────────────────┐
│ 1. 触发与接入层 (复用 Next.js :3000 + FastAPI :8080 + RBAC / 2FA)     │
│    • Web 工作台上传 (.docx / .pdf / 文本)                             │
│    • 外部审批流 Webhook (Bearer isc_xxx，对接 OA / 飞书审批 / CRM)    │
└───────────────────────────────┬──────────────────────────────────────┘
                                │
                                ▼
┌──────────────────────────────────────────────────────────────────────┐
│ 2. 控制面与资产层 (SQLite + 隔离项目空间)                             │
│    • 确定性文档解析器：提取章节树 + 段落 ID 锚点 + 表格/附件索引      │
│    • Playbook 规则库：我方立场 / 主题 / 红线清单 / 兜底规则（默认 22 条）│
│    • 审查记录与审计日志：原件哈希 / 风险条目 / 工具轨迹 / 耗时成本    │
└───────────────────────────────┬──────────────────────────────────────┘
                                │
                                ▼
┌──────────────────────────────────────────────────────────────────────┐
│ 3. 可插拔 Agent Runtime 层 (BaseContractRuntime)                     │
│                                                                      │
│  ┌────────────────────────────────────────┐  ┌─────────────────────┐ │
│  │ 模式 A (内置默认): PydanticAI Runtime   │  │ 模式 B (CLI 引擎)    │ │
│  │                                        │  │ Claude Code / Codex │ │
│  │  [分诊路由] -> 并行专家 Agent:          │  │ CLI Adapter         │ │
│  │   • 商务与付款 Agent                    │  │                     │ │
│  │   • 违约与责任 Agent                    │  │  临时工作区:         │ │
│  │   • 知产与合规 Agent                    │  │  inno-scout-contract-│ │
│  │        ▲  (Tool Calling 闭环)           │  │  <id>-xxxx/         │ │
│  │        ▼                               │  │  ├─ CONTRACT.md     │ │
│  │  @agent.tool 合同工具集:                │  │  ├─ PLAYBOOK.md     │ │
│  │   • search_clauses(query)              │  │  ├─ OUTPUT_SCHEMA.json│ │
│  │   • read_clause(id)                    │  │  └─ TASK.md         │ │
│  │   • cross_reference(ref)               │  └─────────────────────┘ │
│  │   • cross_reference(ref)               │                          │
│  │   • lookup_playbook(topic)             │                          │
│  │   • check_definitions(term)            │                          │
│  │        │                               │                          │
│  │        ▼                               │                          │
│  │  [仲裁与去重 Agent + 确定性锚点校验]    │                          │
│  └────────────────────────────────────────┘                          │
└───────────────────────────────┬──────────────────────────────────────┘
                                │
                                ▼
┌──────────────────────────────────────────────────────────────────────┐
│ 4. 确定性交付层                                                      │
│    • Web 审查台：高/中/低风险筛选 + 原文/修改建议 Diff                │
│    • Word 导出器：按段落 ID 回写 .docx 批注（comment）+ .md 报告      │
│    • 通知与回写：外部审批流 Webhook 回调（callback_url）；飞书卡片通知 │
│      尚未接入                                                         │
└──────────────────────────────────────────────────────────────────────┘
```

> **v1 并发执行模型**：控制面内置 `ReviewScheduler` FIFO 队列，最多 `CONTRACT_MAX_CONCURRENT`（默认 2，记为 X）个槽位并发轮转；`docker` 模式下每个槽位对应一个一次性沙箱容器（通过挂载 `docker.sock` 与共享 `scout_data` 卷启动 `inno-scout contract-sandbox`），Docker 不可用时自动退化为进程内执行。第 3 层的两条 Runtime 均在每个任务的沙箱容器（或进程内）中完成“解析 → 审查 → 锚点校验 → ReviewReport”，交付物回写与回调由控制面完成。

---

## 三、关键模块设计要点

### 1. 结构化文档索引（Parser）
- `.docx` / `.pdf` 上传后先由确定性代码解析为 **章节树 + 段落 ID 索引**（如 `P-014` 对应第 5.2 条、`T-002` 对应报价表、`C-001` 为章节树节点），并抽取术语定义条款（`DefinitionTerm`）。
- Agent 输出的每条风险必须绑定真实的 `paragraph_id` 与 `exact_quote`，通过确定性校验防止幻觉引用，同时为 `.docx` 精准回写批注提供坐标。金额、期限、管辖法院等实体抽取不在 v1 范围。

### 2. 内置 PydanticAI Multi-Agent + Tools Loop
1. **分诊与路由**：快速识别合同类型、主旨与缺失条款（例如缺少保密条款或争议解决条款）。
2. **多专家 Agent 并行审查**：拆分为商务付款、违约赔偿与解约、知产保密与合规三个聚焦专家并行执行，避免单一 Prompt 注意力稀释；每个专家通过 `@agent.tool` 主动检索条款、追踪交叉引用、核对专有名词定义和查询 Playbook 红线。
3. **仲裁与确定性校验**：合并去重、过滤误报、按 Playbook 校准 `high / medium / low` 风险等级，并由代码校验所有引用的 `paragraph_id` 确实存在。

### 3. 外部 Coding Agent Runtime 插件化接入
- 复用 `inno-scout` 现有的加密环境变量/密钥管理与隔离执行模型。
- 当创建审查任务时选择 `runtime: codex` 或 `runtime: claude_code`（`ExternalCliContractRuntime`）时，控制面在临时工作区（`inno-scout-contract-<review_id>-xxxx`）写入带 `[P-xxx]` 锚点的 `CONTRACT.md`、`PLAYBOOK.md`、`OUTPUT_SCHEMA.json` 与 `TASK.md`，无头调用对应 CLI 引擎并回收结构化 JSON；Codex 走内联 prompt（合同与 Playbook 直接进入 prompt），Claude Code 走工作区文件读取流程。风险条目随后同样经控制面确定性锚点校验与 Word 批注回写（Word 批注由控制面用 `python-docx` 生成，CLI 不直接改写 `.docx`）。

### 4. 与 `inno-scout` 现有能力的融合
- **多项目复用（v1 现状）**：合同审查作为独立模块「合同审查」接入现有控制台侧边栏与认证体系（admin/member + TOTP 2FA）；审查记录带可选 `project_id` 字段，但尚未把项目 `role` 扩展为 `contract_review` 项目类型，也暂无项目维度筛选。
- **安全边界保持不变**：后端 `:8080` 继续仅在 Docker 内部网络可达；Web 端上传采用 JSON + `content_base64`、Word 下载采用 `annotated.json` base64 包装经 Next.js `/api/[...path]` 透传；外部审批流通过 `CONTRACT_WEBHOOK_TOKEN`（`Authorization: Bearer <token>`）鉴权调用。
- **沙箱队列**：`ReviewScheduler`（`contracts/scheduler.py`）提供 FIFO 排队与 X 槽位并发上限；Docker 模式下每任务一个一次性容器，进程内模式沿用同一队列与并发上限。

---

## 四、v1 落地决策（已确认，2026-12-21）

1. **Runtime 范围**：默认内置 PydanticAI 多专家 + 工具闭环 Runtime（路线 A，`builtin`；未配置 `LLM_API_KEY` 或 `MOCK_AI=true` 时自动降级为确定性规则引擎），并已通过 `BaseContractRuntime` 抽象接入路线 B 的两个 CLI 引擎适配器（`codex` / `claude_code`，复用 CLI 自定义模型网关，不锁官方模型）。
2. **Word 导出形态**：v1 输出“带 Word 批注（comment）的 `.docx` + Markdown 报告 + `report.json` / `index.json`”，所有风险条目必须通过 `paragraph_id + exact_quote` 确定性锚点校验；原生 Word Track Changes（修订模式红线）留待 v2。
3. **执行与并发（沙箱队列）**：已实现 `ReviewScheduler` FIFO 队列，最多 `CONTRACT_MAX_CONCURRENT`（默认 2，记为 X）个槽位并发轮转；`auto`/`docker` 模式下每个任务在独立的一次性 Docker 沙箱容器内执行 `inno-scout contract-sandbox --request ... --result ... --data-root /app/data`（compose 挂载 `docker.sock` 与共享 `scout_data` 卷），Docker 不可用时自动退化为进程内执行。
4. **接入与交付**：Web 工作台（上传 / 队列状态 / 记录 / 风险清单 / 下载）；外部审批流通过 `POST /api/contracts/webhook/reviews`（`Bearer CONTRACT_WEBHOOK_TOKEN`）触发；创建时可传 `callback_url` 在完成后收到回调；飞书卡片通知尚未接入。
5. 实现细节、API、Docker 部署与实测记录见 [合同审查智能体 v1 实现说明](./contract-review-implementation.md)。
