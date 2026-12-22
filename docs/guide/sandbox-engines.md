# 多引擎与沙箱队列

`inno-scout` 将原先独立的合同审查能力统一收敛到 **Projects（项目）** 架构中：每个项目既是无人值守巡查单元，也承载知识挂载（`knowledge_mounts`）、执行引擎选择（`runtime_engine`）与有界并发沙箱排队，不再存在独立的 `/api/contracts/*` 模块或 `contract-sandbox` 命令。

核心代码位于：

- `src/inno_scout/projects/sandbox.py`：`ProjectSandboxRequest`、`execute_project_analysis()`、`run_project_sandbox_job()`、`ProjectSandboxExecutor`、`ProjectSandboxScheduler`
- `src/inno_scout/engines/`：`codex.py` / `claude_code.py` CLI 适配器、`registry.py`、`probe.py`、`proc.py`
- `src/inno_scout/projects/models.py`：`ProjectRecord.runtime_engine` 与 `knowledge_mounts`

## 三种执行引擎

每个项目通过 `runtime_engine` 字段选择执行引擎（默认 `builtin`），创建或更新项目时可用 `POST/PUT /api/projects` 配置：

| 引擎 | 说明 |
| --- | --- |
| `builtin` | 内置 PydanticAI 巡查分析器（`OpenAIAnalyzer`）。未配置 `LLM_API_KEY` 或 `MOCK_AI=true` 时自动使用本地规则分析器 `MockAnalyzer`。 |
| `codex` | 通过子进程无头调用 Codex CLI（`codex exec --json`），在临时工作目录写入 `OBSERVATIONS.json` / `OUTPUT_SCHEMA.json` / `KNOWLEDGE.md` 后让 CLI 输出符合 `PatrolReport` Schema 的 JSON。 |
| `claude_code` | 通过子进程无头调用 Claude Code CLI（`claude -p --bare`），复用相同的临时工作目录与结构化输出契约。 |

行为约定：

- CLI 引擎沿用自身配置的模型网关，也可用 `ANTHROPIC_BASE_URL` / `ANTHROPIC_AUTH_TOKEN` / `ANTHROPIC_MODEL` 或 `CODEX_MODEL` / `CLAUDE_MODEL` 覆盖模型。
- `MOCK_AI=true` 时所有引擎统一回退到内置规则分析器，并在摘要中标注离线回退。
- CLI 引擎执行失败或超时会优雅降级为内置分析器，不会中断项目巡查。
- 引擎可用性通过 `probe_engine()` 探测（仅检查二进制与 `--version`，不发起模型请求），结果由 `GET /api/engines` 返回。

## 有界并发 FIFO 沙箱队列

`ProjectSandboxScheduler` 为整个控制面维护一个 FIFO 队列与固定数量的沙箱槽位：

- 并发上限 `X = SANDBOX_MAX_CONCURRENT`（默认 `2`），启动时创建 `sandbox-1 … sandbox-X` 共 X 个 worker；
- 每个项目巡查任务入队后等待空闲槽位，同一时刻最多 X 个任务执行；Docker 模式下即最多 X 个沙箱容器同时在跑；
- 每个任务通过 `enqueue(project_id, fn)` 返回的 Future 获取结果或异常，超时/失败只影响该任务自身；
- 队列快照（并发上限、运行中的 `project_id` 与槽位、排队中的 `project_id`、空闲槽位数、后端类型、Docker 就绪状态）可通过 `GET /api/sandbox/queue` 查看。

## 每任务一次性 Docker 沙箱容器

`ProjectSandboxExecutor` 支持两种后端，由 `SANDBOX_MODE` 决定：

- `auto`（默认）：Docker 可用时使用一次性容器，否则退化为进程内执行；
- `docker`：强制使用 Docker 容器，Docker 不可用或无法确定共享卷时报错；
- `process`：始终在当前进程内执行 `execute_project_analysis()`。

Docker 模式下，每个任务在共享数据根目录 `.sandbox/` 下写入请求 JSON，再通过 `docker run --rm` 启动一次性容器执行：

```bash
inno-scout project-sandbox \
  --request /app/data/.sandbox/project-<id>-<token>.request.json \
  --result /app/data/.sandbox/project-<id>-<token>.result.json \
  --data-root /app/data
```

关键细节：

- 容器挂载共享卷到 `/app/data`（compose 已为 scout 挂载 `/var/run/docker.sock` 与 `scout_data` 卷），结果 JSON 写回同一卷供控制面读取；
- `SANDBOX_VOLUME` 留空时，`detect_sandbox_volume()` 会从 `/proc/self/mountinfo` 自动推断 `/app/data` 挂载的命名卷（因此 compose 项目名变化也能工作）；
- 容器带有 `inno-scout.sandbox=true` 与 `inno-scout.project-id=<id>` 标签，并支持 `SANDBOX_MEMORY` / `SANDBOX_CPUS` 资源限制；
- 超过 `SANDBOX_TIMEOUT_SECONDS`（默认 900 秒）时控制面执行 `docker rm -f` 强制清理容器并报错；
- 模型凭据、网关与代理相关环境变量（`LLM_*`、`MOCK_AI`、`ANTHROPIC_*`、`*_PROXY`、`ENGINE_TIMEOUT_SECONDS`、`CODEX_MODEL`、`CLAUDE_MODEL`、`SANDBOX_*`）会按需透传到沙箱容器。

## API 参考

所有接口都要求已登录管理员会话。

| 方法与路径 | 说明 |
| --- | --- |
| `GET /api/engines` | 返回 `{ engines: [...] }`：`builtin`（始终可用，含当前模型与 mock 状态）以及 `codex` / `claude_code` 的可用性探测结果（`available`、`version`、`binary`、`detail`）。 |
| `GET /api/sandbox/queue` | 返回沙箱队列快照：`max_concurrency`、`running`（`[{project_id, slot}]`）、`queued`、`idle_slots`、`backend`（`docker` / `process`）、`docker_ready`。 |
| `POST /api/projects` | 请求体支持 `runtime_engine`（`builtin` / `codex` / `claude_code`）与 `knowledge_mounts`（知识文件夹或笔记路径列表），非法引擎返回 `400`。 |
| `PUT /api/projects/{id}` | 可更新 `runtime_engine` 与 `knowledge_mounts` 等项目字段。 |

## 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `SANDBOX_MAX_CONCURRENT` | `2` | 最大并发沙箱数 X（`sandbox-1 … sandbox-X`）。 |
| `SANDBOX_MODE` | `auto` | 沙箱后端：`auto` / `docker` / `process`。 |
| `SANDBOX_VOLUME` | 空 | 共享卷名；留空时自动探测 `/app/data` 挂载的命名卷。 |
| `SANDBOX_IMAGE` | `inno-scout:latest` | 一次性沙箱容器使用的镜像。 |
| `SANDBOX_MEMORY` | 空 | 单容器内存限制（如 `1g`）。 |
| `SANDBOX_CPUS` | 空 | 单容器 CPU 限制（如 `1.0`）。 |
| `SANDBOX_TIMEOUT_SECONDS` | `900` | 单个沙箱容器执行超时（秒）。 |
| `ENGINE_TIMEOUT_SECONDS` | `600` | CLI 引擎（`codex` / `claude_code`）单次执行超时（秒）。 |
| `CODEX_MODEL` | 空 | 覆盖 Codex CLI 默认模型；留空沿用 CLI 自身配置。 |
| `CLAUDE_MODEL` | 空 | 覆盖 Claude Code CLI 默认模型；留空沿用 CLI 自身配置。 |

此外，`ANTHROPIC_BASE_URL` / `ANTHROPIC_AUTH_TOKEN` / `ANTHROPIC_MODEL` 与 `HTTP_PROXY` / `HTTPS_PROXY` / `NO_PROXY` 会透传给沙箱容器，用于在 Docker 内接入自定义模型网关或宿主机代理（compose 已配置 `host.docker.internal:host-gateway`）。

## 与知识管理的协作

项目通过 `knowledge_mounts` 挂载 Obsidian 风格知识文件夹（例如 `ops/servers`、`sops`、`templates`）。每次巡查执行时实时解析挂载并形成 `knowledge_context`：

- `builtin` 引擎将其作为 `extra_context` 注入 PydanticAI 巡查分析器；
- `codex` / `claude_code` 引擎将其写入临时工作目录的 `KNOWLEDGE.md`，并在 Codex 的内联 prompt 中追加 `===== KNOWLEDGE =====` 段落；
- 沙箱任务请求 `ProjectSandboxRequest.knowledge_context` 携带已解析的上下文，保证容器内与进程内执行一致。

完整知识管理说明见 [知识管理（Obsidian 风格 Markdown 知识库）](./knowledge.md)。
