# 合同审查智能体 v1 实现说明

本文档记录合同审查智能体 v1 的落地实现：已确认的决策、代码结构、两条 Runtime 路线、确定性锚点校验、API、Docker 部署方式与实测结论。设计背景见 [合同审查智能体架构设计](./contract-review-architecture.md)。

## 一、v1 已确认决策

1. **默认 Runtime = 内置路线 A**：`BuiltinContractRuntime`（PydanticAI 多专家 + Tools 闭环），开箱即用，复用现有 `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL`（任意 OpenAI 兼容模型）；未配置 LLM Key 或 `MOCK_AI=true` 时自动降级为确定性规则引擎兜底。
2. **路线 B = 可插拔 CLI 引擎**：通过 `BaseContractRuntime` 抽象接入 `codex` / `claude_code` 两个 CLI 执行引擎（`codex exec --json`、`claude -p --bare`），**复用 CLI 自身配置的自定义模型网关**（如 cc-switch 配的 deepseek-flash、第三方 Anthropic 兼容网关），不锁官方模型。
3. **交付物**：Markdown 审查报告 + 带 Word 批注（comment）的 `.docx` 副本；所有风险条目必须通过 `paragraph_id + exact_quote` 确定性锚点校验。
4. **安全边界不变**：`:8080` 仍只在 Docker 内网可达；`codex` / `claude` CLI 已打入 `scout` 镜像，在容器内以非 root 用户 `scout` 的无头模式运行。

## 二、代码地图

```text
src/inno_scout/
├── engines/                          # CLI 执行引擎无头适配层（可被其他 Agent 复用）
│   ├── models.py                     # EngineProbe / EngineRunResult
│   ├── proc.py                       # run_cli_process：stdin=DEVNULL + 超时杀进程树
│   ├── codex.py                      # CodexEngine：codex exec --json -o（默认不用 --output-schema，prompt 内嵌 JSON Schema 契约）
│   ├── claude_code.py                # ClaudeCodeEngine：claude -p --bare --output-format json --json-schema
│   ├── probe.py                      # 二进制存在性 + --version 探测（不含模型请求）
│   └── registry.py                   # create_cli_engine(kind)
└── contracts/                        # 合同审查智能体
    ├── models.py                     # ContractIndex / Playbook / RiskItem / ReviewReport / ReviewRecord ...
    ├── parser.py                     # 确定性解析：docx（章节树+段落锚点+表格+术语）/ pdf / text
    ├── anchors.py                    # locate_quote / validate_risks / assign_risk_ids
    ├── playbook.py                   # 默认企业 Playbook（22 条规则）+ Markdown 渲染 + 检索
    ├── report.py                     # Markdown 报告渲染 + Word 批注回写 export_annotated_docx
    ├── store.py                      # ContractStore：SQLite 记录/审计日志/文件制品
    ├── pipeline.py                   # compute_review：解析→Runtime→锚点校验→ReviewReport（控制面与沙箱共用）
    ├── service.py                    # ContractReviewService：建单 / 队列执行 / 沙箱编排 / 落库 → 交付物 → 回调
    ├── scheduler.py                  # ReviewScheduler：FIFO 队列 + X 个沙箱槽位 worker
    ├── sandbox_job.py                # run_sandbox_job：一次性沙箱容器内的计算入口（CLI contract-sandbox）
    └── runtime/
        ├── base.py                   # BaseContractRuntime 抽象 + ContractReviewRequest / RuntimeOutcome
        ├── builtin.py                # 路线 A：分诊 → 3 专家并行 → 仲裁；5 个合同工具；规则引擎兜底
        └── external.py               # 路线 B：临时工作区 + CLI 引擎 + 结构化输出回收

src/inno_scout/cli.py                       # CLI 子命令 contract-sandbox（沙箱容器入口）
web/src/app/components/ContractsView.tsx   # 「合同审查」工作台（上传 / 队列状态 / 记录 / 风险清单 / 下载）
web/src/types/contracts.ts                  # 前端类型
tests/test_contracts.py                     # 18 项单测与端到端（含 FastAPI TestClient、调度队列与沙箱）
```

## 三、端到端数据流

```text
POST /api/contracts/reviews (base64)  ──▶ ContractReviewService.create_review()
                                            ├─ 校验大小 / runtime
                                            ├─ sha256 + 落盘 .data/contracts/review-0001/original.docx
                                            └─ contract_reviews 记录 (status=pending) + audit: uploaded
                                         ReviewScheduler.enqueue(review_id) → status=queued，返回 queue_position
                                            （响应里的 review 仍是 create_review 时的 pending 快照）
                                            │
                                            ▼  X 个 worker（槽位 sandbox-1 … sandbox-X）FIFO 取任务
                                         ContractReviewService.run_review(review_id, slot=slot)
                                            ├─ audit: runtime_started（含 runtime / slot）
                                            ├─ docker 后端：写 sandbox_request.json → 启动一次性沙箱容器
                                            │    └─ 容器内 inno-scout contract-sandbox → compute_review()
                                            │       → audit: sandbox_container（容器名/镜像/exit_code/耗时）
                                            ├─ process 后端：控制面进程内直接 compute_review()
                                            ├─ compute_review()（contracts/pipeline.py）
                                            │    ├─ 1. parse_contract()      → ContractIndex（P-xxx / T-xxx / C-xxx）
                                            │    ├─ 2. runtime.review()      → RuntimeOutcome（候选 RiskItem[]）
                                            │    ├─ 3. validate_risks()      → 确定性锚点校验（不通过 → rejected_risks）
                                            │    └─ 4. assign_risk_ids() + OverallRisk → R-001... + 等级
                                            ├─ 5. 落库与交付物：save_report() / index.json / report.md / report.json
                                            │    └─ .docx 原件：export_annotated_docx() → annotated.docx
                                            ├─ 6. 审计事件写入 contract_audit_log
                                            │    （uploaded / queued / runtime_started / [sandbox_container] /
                                            │      parsed / runtime_completed / anchors_validated /
                                            │      docx_annotated / completed；失败写 failed）
                                            └─ 7. 若配置 callback_url → 回调外部审批流
```

## 四、路线 A：内置 PydanticAI 多专家 Runtime

1. **分诊（Triage Agent）** → `contract_type` / `parties` / `missing_clauses` / `focus_topics` / `summary`；
2. **三个专家 Agent 并行**（`asyncio.gather`）：
   - 商务与付款（payment）
   - 违约与责任（liability / termination）
   - 知产与合规（ip / confidentiality / compliance / dispute / other）
3. **合同工具集**（`@agent.tool`，基于 deps 里的 `ContractIndex` + `Playbook`）：
   `search_clauses(query, limit)`、`read_clause(paragraph_id)`、`cross_reference(ref)`、`lookup_playbook(topic)`、`check_definitions(term)`
4. **仲裁 Agent（Arbiter）**：合并去重、剔除误报、按 Playbook 校准等级、最多 15 条、输出 `overall_risk` 与中文 `summary`；
5. **确定性锚点校验**（见下节）——模型输出只是候选，必须过代码校验才能进入报告；
6. **上下文策略**：合同 ≤ 12000 字时给带锚点全文；更长则只给「段落目录」+ 工具按需检索；
7. **无 LLM 兜底**：`MOCK_AI=true` 或 `LLM_API_KEY` 为空时走 `rule_based_review()`（关键词 + 数值启发式，例如违约金 > 20% 直接提示红线；文本未出现「保密/违约/争议解决/知识产权/付款/解除」等关键词时给出「疑似缺少必备条款」）。

## 五、路线 B：外部 CLI 引擎 Runtime（codex / claude_code）

`ExternalCliContractRuntime` 每次审查创建临时沙箱工作区并写入：

```text
<tmp>/CONTRACT.md        带 [P-xxx] 锚点的合同全文（表格为 T-xxx）
<tmp>/PLAYBOOK.md        Playbook 规则（我方立场 + 检查要点 + 默认等级）
<tmp>/OUTPUT_SCHEMA.json 强制结构化输出 Schema（summary / overall_risk / risks[]）
<tmp>/TASK.md            任务书（含锚点、exact_quote 逐字引用、最多 15 条等硬约束）
```

| 引擎 | 无头命令（要点） | 结构化输出回收 |
| :--- | :--- | :--- |
| Codex CLI | `codex exec --json --skip-git-repo-check -s read-only -C <workdir> -o <last.json> [ -m <model> ] <prompt>`；prompt 末尾附 JSON Schema 契约（**默认不传 `--output-schema`**，原因见实测记录；仅 `CodexEngine(use_output_schema=True)` 时才加回，schema 文件写入 `<workdir>/.inno-scout/output_schema.json`） | `-o` 写出的最终消息 JSON（默认 `<workdir>/.inno-scout/last_message.json`；解析前剥离 code fence / 前后说明文字）+ JSONL 事件（`thread.started` / `turn.completed` / usage） |
| Claude Code | `claude -p <prompt> --bare --output-format json --json-schema <schema-json> [ --model <model> ]`（cwd = workdir） | stdout JSON 的 `structured_output` + `session_id` + `total_cost_usd` + `usage` + `modelUsage` |

**无头适配层（`engines/`）已处理的坑（均来自真机实测）**：

- **stdin 必须关闭**：`codex exec` 检测到 stdin 非 TTY 会等待 EOF，`run_cli_process` 默认 `stdin=DEVNULL`；
- **stderr 不能作为成功判据**：Codex 的 stderr 常有自身登录态刷新的 401 噪声；成功 = exit 0 + JSONL 出现 `turn.completed` + 拿到结构化 JSON；
- **Claude 必须 `--bare`**：否则会加载用户全局 MCP（实测会被 `npx -y @heroui/react-mcp` 卡住）、插件、hooks、keychain，或改写 `~/.claude.json`；
- **硬超时 + 杀进程树**：Claude 对网关 503 会退避重试 11 次；`run_cli_process` 超时后 Windows 用 `taskkill /F /T`、POSIX 用 `killpg` 清理整棵进程树；
- **CLI 路径动态解析**：`shutil.which`（`claude` 是 npm 的 `.CMD`，`codex` 是 WindowsApps 路径）；
- **自定义模型网关**：
  - Claude：进程环境变量优先（Docker 用），否则读 `~/.claude/settings.json` 的 `env` 块（宿主 / cc-switch）；`--bare` 要求 `ANTHROPIC_API_KEY`，缺省用 `ANTHROPIC_AUTH_TOKEN` 兜底；
  - Codex：默认直接吃 `~/.codex/config.toml`（或 `CODEX_HOME`）当前配置，`CONTRACT_CODEX_MODEL` 非空时才追加 `-m` 覆盖。
- **Codex 的 `--output-schema` 在自定义 responses 网关下会压扁输出**（见下方归因实验）：`CodexEngine` 默认 `use_output_schema=False`，改为 prompt 末尾附 JSON Schema 契约 + `-o` 解析；
- **Codex 在临时沙箱目录读文件不可靠**（实测耗尽 ~279k tokens 后放弃读 `TASK.md`/`CONTRACT.md`）：Codex 走**内联 prompt**（合同 + Playbook 直接进 prompt），Claude Code 继续用文件沙箱流程。

### 实测记录（本机，2026-12-21）

| 引擎 | 配置 | 结果 |
| :--- | :--- | :--- |
| Codex CLI（修复后） | cc-switch：`deepseek-flash` @ `127.0.0.1:15721` | ✅ 15 条候选风险，**15/15 通过锚点校验**，output_tokens 21656（reasoning 17475）。修复：默认不用 `--output-schema` + Codex 走内联 prompt。 |
| 容器内 Codex（Docker，修复后） | 稳定版 `0.179.0` + `CODEX_HOME` 指向 `host.docker.internal:15721` | ✅ 15 条候选、**15/15 锚点校验**，output_tokens 21444（reasoning 17570） |
| Claude Code | cc-switch：自定义网关 `openai-proxy.miracleplus.com` | 51.6s 完成，返回 15 条风险，**15/15 通过确定性锚点校验**，模型 `claude-sonnet-5[1m]`。 |
| 内置规则引擎（mock） | 无 LLM Key | 命中预付款 / 违约金 / 自动续约 / 缺失条款等，全部通过锚点校验；单测覆盖。 |
| 容器内 Claude Code（Docker） | 同上网关 + 宿主代理 `host.docker.internal:7890` | ✅ 15 条风险、锚点齐全，`claude-opus-5-5`，成本约 $0.54 |

> 归因说明：早先 Codex 出现的「输出稀疏（0–1 条 / 出现 `...` 占位符）」**不是模型能力问题，也不是 alpha 版 CLi 的 bug**。

**Codex 输出稀疏归因实验（2026-12-21，同一网关同一模型 deepseek-flash）**：

| 实验 | 结果 |
| :--- | :--- |
| 绕过 CLI 直连网关 `/responses`（`json_schema` strict） | 13 条风险 / 18.3s |
| host `0.179.0-alpha.5.1` 不带 `--output-schema` | 14 条 / 53.3s |
| host `0.179.0-alpha.5.1` 带 `--output-schema` | **0 条 / 10.6s**（output_tokens 166） |
| 容器稳定版 `0.179.0` 带 `--output-schema` | **1 条 / 19.2s**（output_tokens 293） |
| 容器稳定版 `0.179.0` 不带 `--output-schema` | 15 条 / 70.1s |

结论：问题出在 Codex CLI 0.179 的 `--output-schema` 路径与自定义 `wire_api = "responses"` 网关的组合（alpha / 稳定版均复现），模型本身与网关直连 json_schema 都正常。

## 六、确定性锚点校验（信任根基）

`contracts/anchors.py`：

- `locate_quote(paragraph_text, exact_quote)`：先逐字匹配，再忽略空白/全角空格/大小写匹配并**映射回原始字符区间**（Word 批注按它锚定 run 区间）；
- `validate_risks(risks, index, playbook)`：`paragraph_id` 必须存在、`exact_quote` 必须出自该段落原文；不通过 → 进入 `rejected_risks`（附 `validation_note`），**不会进入报告风险清单**；未知 `rule_id` 保留但附备注；
- `assign_risk_ids`：按 严重度降序 → 段落顺序 排序并分配 `R-001...`；
- `OverallRisk.from_risks`：取最高等级（无风险 = `none`）。

## 七、交付物与存储

```text
.data/contracts/review-0001/
  original.docx   # 原件（按扩展名保留）
  index.json      # ContractIndex（段落锚点/章节树/术语）
  report.json     # ReviewReport 完整 JSON
  report.md       # Markdown 审查报告
  annotated.docx  # 带 Word 批注的副本（仅 .docx 原件；python-docx add_comment 写真实 w:comment）
  # docker 沙箱模式下还会留下一次性容器的输入/输出文件（供审计回溯）：
  sandbox_request.json / sandbox_result.json
```

SQLite 表：`contract_reviews`（记录、计数、等级、耗时、成本、report_json）、`contract_audit_log`（每次流转的审计事件）。

## 八、API 一览（均经 Next.js `/api/[...path]` 代理）

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| GET | `/api/contracts/runtimes` | 运行时清单 + CLI 探测（available / version / detail） |
| GET | `/api/contracts/playbook` | 默认 Playbook 规则 |
| GET | `/api/contracts/queue` | 沙箱队列状态：`{queue: {max_concurrency, running:[{review_id, slot}], queued:[ids], idle_slots}, sandbox: {mode, backend, max_concurrency, volume, image}}` |
| GET | `/api/contracts/reviews?limit=50` | 审查记录列表 |
| POST | `/api/contracts/reviews` | 发起审查：`{title, filename, content_base64, runtime: "builtin"\|"codex"\|"claude_code", project_id?, callback_url?}`，返回 `{review, queue_position}` |
| GET | `/api/contracts/reviews/{id}` | 详情：`{review, report, audit}`（前端轮询直到 completed/failed） |
| GET | `/api/contracts/reviews/{id}/report.md` | Markdown 报告（text/markdown） |
| GET | `/api/contracts/reviews/{id}/annotated.docx` | 批注版 Word（二进制，直连后端时可用） |
| GET | `/api/contracts/reviews/{id}/annotated.json` | 批注版 Word 的 base64 JSON（**前端下载走这个**：Next 代理按文本透传，二进制会被破坏） |
| DELETE | `/api/contracts/reviews/{id}` | 删除记录与制品 |
| POST | `/api/contracts/webhook/reviews` | 外部审批流触发（`Authorization: Bearer <CONTRACT_WEBHOOK_TOKEN>`；该路径豁免 `x-internal-token` 校验，由 Bearer 独立鉴权；未配置 Token 返回 403，Token 错误返回 401；请求体同创建接口，`content` 可直接传文本，返回 `{review, queue_position}`） |

完成回调（可选）：创建时传 `callback_url`，审查完成后 POST `{event: "contract_review.completed", review_id, title, filename, runtime, overall_risk, summary, risks[]}`，配置了 `CONTRACT_WEBHOOK_TOKEN` 时携带 `Bearer <CONTRACT_WEBHOOK_TOKEN>`；成功/失败均写审计日志（`callback_sent` / `callback_failed`）。

## 九、Docker 部署（依赖全部走国内源）

**镜像源约定**（`Dockerfile` / `web/Dockerfile`）：

| 依赖类型 | 源 | 说明 |
| :--- | :--- | :--- |
| ghcr 镜像（uv） | `ghcr.nju.edu.cn/astral-sh/uv:python3.12-bookworm-slim` | 南京大学 ghcr 镜像；`docker.1ms.run` 不代理 ghcr |
| Docker Hub 官方镜像 | `docker.1ms.run/library/python:3.12-slim-bookworm`、`docker.1ms.run/library/node:22-bookworm-slim`、`docker.1ms.run/library/node:22-alpine` | python / node |
| PyPI（uv 同步依赖） | `https://pypi.tuna.tsinghua.edu.cn/simple` | 通过 `UV_DEFAULT_INDEX` + `UV_INDEX_URL` 注入；`uv.lock` 里锁定的是 pythonhosted URL，`--frozen` 会忽略索引覆盖，因此容器内**不加 `--frozen`** 重新解析（只影响构建产物，不改仓库 uv.lock） |
| npm | `https://registry.npmmirror.com` | `agent_cli` 阶段安装 `@openai/codex` / `@anthropic-ai/claude-code`；web 镜像 `npm ci/install` |

**Dockerfile 要点**：

- 新增构建阶段 `agent_cli`（基于 node 镜像）：`npm install -g @openai/codex @anthropic-ai/claude-code`，并**显式补装 Codex 平台二进制别名包**：
  `npm install -g "@openai/codex-<platform>@npm:@openai/codex@<version>-<platform>"`（npm 全局安装漏装了这个 optional alias，缺了会报 `Missing optional dependency @openai/codex-linux-x64`）；
- 新增构建阶段 `docker_cli`（`docker.1ms.run/library/docker:27-cli`）：只拷贝 `/usr/local/bin/docker` 到 runtime 镜像，供控制面通过挂载的 `docker.sock` 拉起一次性沙箱容器；
- runtime 阶段 `COPY --from=agent_cli /usr/local/lib/node_modules /usr/local/lib/node_modules`，然后**用 `ln -sf` 建 `/usr/local/bin/codex` → `@openai/codex/bin/codex.js`、`/usr/local/bin/claude` → `@anthropic-ai/claude-code/bin/claude.exe`**：`COPY --from` 会把符号链接解引用成普通文件，codex 入口脚本要靠自身路径反查 package root 找平台包，拷贝会破坏解析；
- `docker-compose.yml` 为 scout 增加 `extra_hosts: host.docker.internal:host-gateway`（容器内访问宿主机模型网关，如 `http://host.docker.internal:15721/v1`），并挂载 `/var/run/docker.sock`、`group_add: ["0"]`、注入 `CONTRACT_SANDBOX_VOLUME: "${CONTRACT_SANDBOX_VOLUME:-inno-scout_scout_data}"`（沙箱容器编排，详见第十二节）；
- 已实测：`docker compose build scout` 成功；容器内 `codex --version` → `codex-cli 0.179.0`，`claude --version` → `2.1.353 (Claude Code)`，`node --version` → v22.24.0。

**容器内端到端验证（已实测）**：

- 容器内运行内置路线 A（mock 规则引擎）：`completed`，7 条风险全部通过锚点校验，交付物齐全（`report.md` / `report.json` / `annotated.docx` / `index.json` / `original.docx`）；
- 容器内运行路线 B（真实 Claude Code CLI，经 `ANTHROPIC_BASE_URL` + `ANTHROPIC_AUTH_TOKEN` 注入自定义网关）：15 条风险、引文锚点齐全，模型 `claude-opus-5-5`，成本约 $0.54；
- **注意容器出网**：若宿主机通过本地代理访问模型网关（如 Clash `127.0.0.1:7890`），容器默认没有直连外网能力（实测 `ECONNREFUSED` / 连接超时）。在 `.env` 设置 `HTTP_PROXY=http://host.docker.internal:7890`、`HTTPS_PROXY=http://host.docker.internal:7890`（compose 已加 `extra_hosts`）后即可，容器内实测通过。

**Docker 内给 CLI 引擎配自定义模型（二选一）**：

1. **环境变量（推荐，容器友好）**：在 `.env` 填 `ANTHROPIC_BASE_URL` / `ANTHROPIC_AUTH_TOKEN`（可选 `ANTHROPIC_MODEL`）即可让 Claude Code 引擎生效；`CONTRACT_CLAUDE_MODEL` / `CONTRACT_CODEX_MODEL` 可覆盖模型。
2. **挂载宿主机配置**：取消 `docker-compose.yml` 中 `${HOME}/.claude:/app/.claude:ro`、`${HOME}/.codex:/app/.codex:ro` 注释。注意宿主机 Codex 的 `base_url` 若为 `127.0.0.1`，容器内要改成 `http://host.docker.internal:15721/v1`。

新增环境变量（`.env.example`）：`CONTRACT_WEBHOOK_TOKEN`、`CONTRACT_ENGINE_TIMEOUT_SECONDS`（默认 600）、`CONTRACT_CODEX_MODEL`、`CONTRACT_CLAUDE_MODEL`、`CONTRACT_MAX_UPLOAD_MB`（默认 20）。

## 十、测试

`uv run pytest -q` → 27 passed（`tests/test_smoke.py` 9 + `tests/test_contracts.py` 18）；`uv run ruff check src tests` 全绿；`web` 下 `npx tsc --noEmit` 与 `npm run build` 通过。

新增测试（`tests/test_contracts.py`）覆盖：docx/text 解析与锚点编号一致性、空白容错定位、幻觉锚点剔除、规则引擎 → 报告渲染、Word 批注（`word/comments.xml`）、Codex JSONL / Claude JSON 解析与命令拼装、stub 引擎端到端（含沙箱文件断言）、失败路径、FastAPI 全流程（含 webhook 鉴权与内部 Token 豁免），以及调度队列并发上限 + FIFO、重启恢复、`run_sandbox_job`、docker 命令拼装。

## 十一、已知限制与下一步

- **Codex 引擎**：已通过真实端到端（15/15 锚点校验）。默认不使用 `--output-schema`（该路径在自定义 responses 网关下有缺陷）；若换网关或升级 CLI 可设 `CodexEngine(use_output_schema=True)` 复测。Codex 走内联 prompt，超长合同（数万字以上）会显著增加 token 消耗。
- **Playbook 目前为全局默认**（22 条），尚未做项目级 Playbook 编辑/覆盖与「我方立场（甲方/乙方）切换」。
- **PDF 解析为文本行级**（无表格/版式），复杂 PDF 建议先转 `.docx`。
- **尚未接入飞书卡片通知**（目前只有 Markdown/Word 交付物 + 可选 callback_url）。
- **Word 为批注（comment）形态**，非原生 Track Changes（修订模式）；含超链接/域代码的复杂段落批注可能退化为整段锚定。
- 前端工作台目前是单文件视图（上传/列表/详情/下载），尚无审批流按钮与项目维度筛选。

## 十二、沙箱排队与并发轮转（N 个任务 / 最大并发 X）

系统内置一个 **合同审查任务队列 `ReviewScheduler`**：任意多个任务（N）按 FIFO 入队，**同一时刻最多 X 个沙箱槽位在跑**；`docker` 模式下每个槽位对应一个一次性沙箱容器，因此**任何时刻最多只有 X 个沙箱容器在执行**。

### 1. 状态机与队列

```text
POST /api/contracts/reviews  →  pending（create_review 落库）
                              →  queued（scheduler.enqueue 入队，HTTP 响应返回 queue_position；
                                 响应里的 review 仍是创建时的 pending 快照）
                              →  running（被某个槽位 sandbox-k 领走）
                              →  completed / failed
```

- `ReviewScheduler`（`contracts/scheduler.py`）：一个 `asyncio.Queue` + **X 个 worker 协程**（槽位 `sandbox-1 … sandbox-X`）。worker 从队列 FIFO 取任务 → 调用 `ContractReviewService.run_review(review_id, slot="sandbox-k")` → 完成后继续取下一个，实现"槽位轮转"；
- 槽位即并发闸门：**X 个 worker ⇒ 同时执行数 ≤ X**（无需 semaphore）；
- 审计事件：`queued`（含排队位置/并发上限）、`runtime_started`（含 slot）、`sandbox_container`（容器名 / 镜像 / exit_code / 耗时）、`completed`（含 sandbox 后端与 slot）；
- **重启恢复**：`resume_from_store()` 在服务启动时把 `pending/queued` 的任务重新入队；上一轮遗留的 `running`（被中断）标记为 `failed` 并写审计；
- API：`GET /api/contracts/queue` 返回 `{queue: {max_concurrency, running:[{review_id, slot}], queued:[ids], idle_slots}, sandbox: {mode, backend, max_concurrency, volume, image}}`；`POST /api/contracts/reviews`（及 webhook）返回 `queue_position`。

### 2. 沙箱执行模式（每任务一个一次性容器）

`CONTRACT_SANDBOX_MODE`：`auto`（默认：Docker 可用→docker，否则进程内）/ `docker` / `process`。

**docker 模式**（`auto` 下检测到 docker CLI + daemon + 共享卷时启用）：控制面为每个任务执行：

```text
docker run --rm --name inno-scout-sbx-<review_id>-<rand> \
  --label inno-scout.sandbox=true --label inno-scout.review-id=<id> \
  --add-host host.docker.internal:host-gateway \
  -v <CONTRACT_SANDBOX_VOLUME>:/app/data \
  [-e KEY=VALUE ...]   # 透传白名单，见下方说明 \
  [--memory <CONTRACT_SANDBOX_MEMORY>] [--cpus <CONTRACT_SANDBOX_CPUS>] \
  <CONTRACT_SANDBOX_IMAGE> contract-sandbox --data-root /app/data \
    --request /app/data/contracts/review-0001/sandbox_request.json \
    --result  /app/data/contracts/review-0001/sandbox_result.json
```

- 沙箱容器内执行 `inno-scout contract-sandbox`（CLI 子命令定义在 `src/inno_scout/cli.py`，参数 `--request` / `--result` / `--data-root`，默认 `--data-root /app/data`）：读 `sandbox_request.json` → 读共享卷上的原件 → `compute_review()`（解析 → Runtime 审查 → 确定性锚点校验 → `ReviewReport`）→ 写 `sandbox_result.json`（`{ok, report, index, audit}`）；
- 透传给沙箱容器的环境变量白名单（`service.py` `_SANDBOX_ENV_KEYS`，仅对非空值注入）：`LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL`、`LLM_TIMEOUT_SECONDS`、`MOCK_AI`、`ANTHROPIC_BASE_URL`、`ANTHROPIC_AUTH_TOKEN`、`ANTHROPIC_API_KEY`、`ANTHROPIC_MODEL`、`HTTP_PROXY`、`HTTPS_PROXY`、`http_proxy`、`https_proxy`、`NO_PROXY`、`no_proxy`、`CONTRACT_CODEX_MODEL`、`CONTRACT_CLAUDE_MODEL`、`CONTRACT_ENGINE_TIMEOUT_SECONDS`；若服务以 `--mock-ai` 启动且进程环境未设置 `MOCK_AI`，额外补 `-e MOCK_AI=true`；
- 控制面回收结果后照常落库 / 生成 `report.md`、`report.json`、`annotated.docx`、`index.json` 并触发回调；沙箱容器 `--rm` 自动销毁；
- 超时（`CONTRACT_SANDBOX_TIMEOUT_SECONDS`，默认 900s）→ 杀 docker run 客户端并 `docker rm -f` 残留容器；
- **进程内模式**（`process` 或 docker 不可用时的 auto 兜底）：同一个队列 / 同一 X 上限，只是 `compute_review()` 直接在 scout 进程里跑，不启容器。

**部署前提（compose 已配好）**：scout 挂载 `/var/run/docker.sock`；`group_add: ["0"]` 让非 root 的 scout 用户能访问 socket（Docker Desktop 上 socket 为 root:root 660；Linux 宿主机可改为 docker 组 gid）；`CONTRACT_SANDBOX_VOLUME` 默认 `inno-scout_scout_data`（与 compose 的 `scout_data` 卷同名），容器内未显式配置时还会从 `/proc/self/mountinfo` 自动探测 `/app/data` 的命名卷；镜像用 `CONTRACT_SANDBOX_IMAGE`（默认 `inno-scout:latest`，须与当前运行镜像一致）。

> 安全提示：挂载 docker.sock 等价于把宿主机 Docker 控制权交给 scout 容器（可创建特权容器）——仅在可信环境启用；建议配合 `CONTRACT_SANDBOX_MEMORY` / `CONTRACT_SANDBOX_CPUS` / 超时限制资源，并保持 `:8080` 只在 Docker 内网可达。

### 3. 新增配置（`.env.example` 已含）

| 变量 | 默认 | 说明 |
| :--- | :--- | :--- |
| `CONTRACT_MAX_CONCURRENT` | 2 | **X：最大并发沙箱数**（= 最多同时执行的审查数 / 最多同时运行的沙箱容器数） |
| `CONTRACT_SANDBOX_MODE` | auto | `auto` / `docker` / `process` |
| `CONTRACT_SANDBOX_VOLUME` | (compose 默认 `inno-scout_scout_data`) | 共享卷名（docker 模式） |
| `CONTRACT_SANDBOX_IMAGE` | inno-scout:latest | 沙箱容器镜像 |
| `CONTRACT_SANDBOX_MEMORY` / `CONTRACT_SANDBOX_CPUS` | 空 | 单沙箱容器资源限制（如 `1g` / `1.0`） |
| `CONTRACT_SANDBOX_TIMEOUT_SECONDS` | 900 | 单沙箱容器超时 |

### 4. 实测结果（2026-12-21）

- **X=2，N=6**（docker 模式，`MOCK_AI=true` 规则引擎）：6 个任务全部在独立沙箱容器完成；采样 38 次队列快照，`max_observed_running=2`、`max_observed_queued=4`；槽位只出现 `sandbox-1/sandbox-2`；审计时间区间重叠计算最大并发=2；`queue_position` 序列 `[1,1,1,2,3,4]`（worker 即时取走任务，位置实时变化属正常）；单个沙箱容器耗时约 1.7–1.9s。
- **X=3，N=6**：`max_observed_running=3`，槽位 `sandbox-1..3`，全部 completed。
- **真模型**：`runtime=claude_code` 在沙箱容器 `inno-scout-sbx-1-*` 中完成审查（53.3s，15 条风险，15/15 锚点通过，`claude-opus-5-5`），审计链 `uploaded → queued → runtime_started → sandbox_container → parsed → runtime_completed → anchors_validated → completed`。
- 单测：`tests/test_contracts.py` 新增 4 项（并发上限+FIFO、重启恢复、`run_sandbox_job`、docker 命令拼装，并更新 API 全流程用例断言 queue），总计 27 passed（`tests/test_contracts.py` 18 项 + `tests/test_smoke.py` 9 项）。

### 5. 已知限制

- docker 沙箱模式下 **Codex 引擎**依赖的本地 `~/.codex` 配置不会挂进沙箱容器（`CODEX_HOME` 路径不同）；如需 Codex + docker 沙箱，请改用 `CONTRACT_SANDBOX_MODE=process`，或等后续支持给沙箱挂载配置卷；`builtin` 与 `claude_code`（环境变量网关）在 docker 沙箱下已实测可用；
- 队列为进程内内存队列（单实例控制面），无优先级 / 取消 / 重试策略；重启会重排 `pending/queued` 并失败化 `running`；
- 沙箱容器镜像必须与当前 scout 镜像同版本（默认 `inno-scout:latest`）。
