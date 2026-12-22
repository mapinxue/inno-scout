# inno-scout

**面向内部服务的多项目无人值守 AI Agent 巡查平台。**

`inno-scout` 将 HTTP 健康检查、基础安全巡检、AI 风险研判、告警通知和远程执行节点放进同一个控制台。你可以为不同项目分别描述值守目标、配置巡查周期与输出规范，让 Agent 按计划持续运行，并把异常定位和修复建议送到飞书或 Webhook。

`Python 3.11+` · `FastAPI` · `PydanticAI` · `Next.js 15` · `Node.js 22` · `SQLite` · `Docker`

[在线文档](https://mapinxue.github.io/inno-scout/) · [源码仓库](https://gitee.com/pinxue/inno-scout)

## 核心能力

- **AI 引导的巡检闭环**：描述项目目标后，由 AI 生成信息采集表单，再把服务清单、周期、输出要求和阈值整理成可执行计划；每一步都可以人工修改。
- **健康与安全巡查**：检查 HTTP 可用性、状态码、响应耗时、响应体关键字、TLS 证书有效期、安全响应头和疑似暴露的敏感路径。
- **结构化 AI 研判**：基于 PydanticAI 输出统一的风险等级、执行摘要、问题列表、证据和修复建议，并对模型输出做 Schema 校验与重试。
- **项目级告警配置**：每个项目可独立设置巡查周期、最低告警等级、冷却时间和飞书或通用 Webhook。
- **远程 Target Runner**：把轻量执行节点部署到隔离内网或私有 VPC，通过单向出网完成心跳、拉取任务和回传观测，无需开放入站端口。
- **自定义插件工作台**：在浏览器中编写和试跑 Python 或 TypeScript 脚本，管理插件专属环境变量，并用 `plugin.md` 记录用途与输入输出契约。
- **知识管理（Obsidian 风格）**：在 `<data_dir>/knowledge/` 下以纯文件夹树 + Markdown 笔记维护企业知识，上传 `.docx` / `.pdf` / `.md` / `.txt` / `.yaml` / `.json` / `.csv` 等材料后由 PydanticAI 蒸馏为带 YAML frontmatter 的结构化 Markdown，支持编辑与 AI 再蒸馏（`MOCK_AI=true` 时确定性兜底）；知识文件夹（如 `ops/servers`、`sops`、`templates`）统一通过项目的 `knowledge_mounts` 挂载注入。
- **多引擎与沙箱队列**：项目可按需选择 `builtin`（PydanticAI）/ `codex`（Codex CLI 无头）/ `claude_code`（Claude Code CLI 无头）执行引擎（`runtime_engine`）；项目巡查任务经 FIFO 有界并发队列调度（最多 `SANDBOX_MAX_CONCURRENT` 个槽位 `sandbox-1..X`，默认 2），每个任务在一次性 Docker 沙箱容器中执行 `inno-scout project-sandbox`（自动探测 `/app/data` 共享卷，Docker 不可用时自动回退 `process` 模式）。
- **集中式管理控制台**：查看项目、问题流、巡查历史、风险趋势、Runner 节点与插件，支持中文/英文界面。

## 巡查如何运行

```text
新建项目
  → 描述值守目标
  → AI 生成需要补充的信息
  → 填写服务、周期、延迟阈值和安全强度
  → AI 生成巡查计划与输出规范
  → 人工确认周期、通知通道和执行节点
  → 启动首轮巡查并持续调度
  → 收集观测 → AI 研判 → 告警与历史留档
```

项目配置和巡查历史保存在 SQLite 中，控制面每 15 秒检查一次到期任务。未绑定 Runner 的项目由控制面直接采集；绑定 Runner 的项目会先下发采集任务，收到观测后再由控制面统一研判和告警。

## 系统架构

```text
Browser
  │  HttpOnly Session Cookie
  ▼
web — Next.js :3000（唯一对外入口）
  │  服务端代理 /api/*，注入 X-Internal-Token
  ▼
scout — FastAPI 控制面 :8080（仅 Docker 内网可见）
  ├─ 登录、TOTP 2FA 与项目级通知配置
  ├─ 多项目调度器与 SQLite 历史
  ├─ PydanticAI Intake / Plan / Patrol Agents
  ├─ KnowledgeStore + KnowledgeExtractor（Obsidian 风格 Markdown 知识管理 + 项目 knowledge_mounts 挂载）
  ├─ 多引擎与沙箱队列：ProjectSandboxScheduler（X 槽位）+ ProjectSandboxExecutor + engines/（builtin / codex / claude_code）
  ├─ 内置健康与安全采集器
  └─ Runner 任务队列与插件试跑
           ▲
           │ docker.sock + 共享卷：每任务一次性沙箱容器（inno-scout project-sandbox）
           │
      Sandbox Container
           ▲
           │ HTTPS 出网：heartbeat → poll → report
           │
    Target Runner（目标内网 / VPC）
```

## 快速开始

### 1. 准备环境

- Docker 与 Docker Compose v2
- 一个兼容 OpenAI 协议的模型 API Key，**或**设置 `MOCK_AI=true` 使用本地规则引擎体验完整流程

### 2. 克隆并初始化配置

```bash
git clone https://gitee.com/pinxue/inno-scout.git
cd inno-scout
cp .env.example .env
cp config/targets.example.yaml config/targets.yaml
```

编辑 `.env`。下面以 DeepSeek 为例：

```dotenv
LLM_API_KEY=sk-你的模型Key
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat
MOCK_AI=false

INTERNAL_API_TOKEN=请替换为高强度随机字符串
ADMIN_USERNAME=admin
ADMIN_PASSWORD=请替换为高强度密码
```

暂时没有模型 Key 时，设置 `MOCK_AI=true` 即可跳过模型调用。OpenAI 或其他 OpenAI 兼容网关只需修改 `LLM_BASE_URL` 与 `LLM_MODEL`。

### 3. 启动服务

```bash
docker compose up -d --build
docker compose ps
```

打开 <http://localhost:3000>，使用 `.env` 中的管理员账号登录。首次登录后建议立即绑定 TOTP 2FA，并离线保存 8 个一次性恢复码。

### 4. 创建第一个值守项目

1. 点击「新建项目」，填写项目名称和一个初步目标。
2. 让 AI 索取所需信息。服务列表每行一个，可使用以下格式：

   ```text
   user-api|https://api.internal.example|/health
   order-api|https://order.internal.example|/ready
   ```

   也可以只填写完整 URL，系统会推导服务名与健康检查路径。
3. 检查 AI 生成的巡查行程、周期和输出规范，并按需调整。
4. 选择飞书或通用 Webhook、告警冷却时间和执行节点。
5. 点击启动。控制台会先执行首轮巡查，之后按项目周期自动运行。

## 常用配置

| 变量 | 说明 |
| --- | --- |
| `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL` | OpenAI 兼容模型的凭据、地址与模型名 |
| `MOCK_AI` | 设为 `true` 时使用本地规则分析器，不调用外部模型 |
| `INTERNAL_API_TOKEN` | Web 服务访问后端 API 的内部令牌，同时用于加密插件密文变量 |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | 控制台初始管理员账号与密码 |
| `COOKIE_SECURE` | 使用 HTTPS 部署时设为 `true`，为会话 Cookie 增加 Secure 属性 |
| `STATE_DB_PATH` | SQLite 状态文件路径；Docker Compose 默认使用持久化卷 |
| `FEISHU_WEBHOOK_URL` / `GENERIC_WEBHOOK_URL` | CLI 或兼容巡查使用的全局通知目标；控制台项目在项目向导中单独配置 |
| `ALERT_COOLDOWN_MINUTES` | CLI 巡查的默认告警冷却时间 |
| `SANDBOX_MAX_CONCURRENT` | 项目巡查沙箱队列最大并发槽位数（`sandbox-1..X`，默认 2） |
| `SANDBOX_MODE` | 沙箱后端：`auto`（有 Docker 用一次性容器，否则进程内）/ `docker` / `process` |
| `SANDBOX_VOLUME` / `SANDBOX_IMAGE` | Docker 沙箱使用的共享卷（留空自动探测 `/app/data` 挂载卷）与镜像（默认 `inno-scout:latest`） |
| `SANDBOX_MEMORY` / `SANDBOX_CPUS` / `SANDBOX_TIMEOUT_SECONDS` | 单容器资源限制与执行超时（默认 900 秒） |
| `ENGINE_TIMEOUT_SECONDS` / `CODEX_MODEL` / `CLAUDE_MODEL` | CLI 引擎单次执行超时（默认 600 秒）与模型覆盖（留空沿用 CLI 自身配置） |

完整配置请参考 [`.env.example`](.env.example) 与 [`config/targets.example.yaml`](config/targets.example.yaml)。

## 使用 Target Runner 巡查内网服务

当控制面无法直接访问目标服务时，在目标网络中运行 Runner：

1. 在控制台左侧打开「节点 / Runners」，点击「注册 Runner」。
2. 复制只显示一次的 `isr_...` Token。
3. 将 `inno-scout` 镜像推送到目标环境可访问的镜像仓库，然后启动：

   ```bash
   docker run -d \
     --name inno-scout-runner \
     --restart unless-stopped \
     your-registry/inno-scout:latest runner \
     --server https://scout.example.com \
     --token isr_你的RunnerToken \
     --poll-seconds 10
   ```

   也可以在能够获取源码的运行环境中使用 CLI：

   ```bash
   uv run inno-scout runner \
     --server http://localhost:3000 \
     --token isr_你的RunnerToken
   ```

4. 回到项目配置的第 3 步，在「执行节点」中选择该 Runner。

Runner 会主动发送心跳、拉取任务，在本地执行健康与安全采集，再把观测结果回传控制面。它只需要访问控制面的 HTTPS 地址，不接收控制面入站连接。

## 自定义插件

在控制台打开「插件 / Plugins」，可以创建 Python（`main.py`）或 TypeScript（`main.ts`）插件：

- 使用 `plugin.md` 描述插件用途、依赖变量、输入与输出契约；
- 为插件单独配置明文变量或密文变量，密文在界面中脱敏显示；
- 脚本从 `PLUGIN_INPUT_JSON` 读取试跑入参，把结构化 JSON 写到 `stdout`；
- 执行器会在独立临时目录中运行脚本，只注入白名单基础环境变量与该插件自己的变量，并按设置的超时时间终止进程。

**当前边界：** 插件工作台目前用于独立编写、管理和试跑脚本，尚未自动编入项目的定时巡查流程；定时巡查使用的是内置健康与安全采集器。

## 项目的执行引擎与沙箱队列

项目创建/编辑时选择执行引擎（`runtime_engine`）：

- `builtin`（默认）：内置 PydanticAI 巡查分析器；未配置 `LLM_API_KEY` 或 `MOCK_AI=true` 时自动降级为确定性规则分析器；
- `codex` / `claude_code`：复用镜像内置的 Codex CLI / Claude Code CLI 无头执行，沿用 CLI 自身的模型配置或自定义网关（`CODEX_MODEL` / `CLAUDE_MODEL` 可覆盖模型）。

项目的巡查任务经内置 FIFO 队列调度，最多 `SANDBOX_MAX_CONCURRENT`（默认 2）个沙箱并发（槽位 `sandbox-1..X`）；Docker 模式下每个任务在一次性沙箱容器中执行 `inno-scout project-sandbox --request ... --result ... --data-root /app/data`（compose 已挂载 `/var/run/docker.sock` 与共享 `scout_data` 卷，控制面会自动探测 `/app/data` 挂载卷），Docker 不可用时自动退化为 `process` 进程内执行。可用 `GET /api/engines` 查看引擎探测结果、`GET /api/sandbox/queue` 查看队列与槽位状态；项目同时通过 `knowledge_mounts` 挂载知识文件夹（如 `ops/servers`、`sops`、`templates`）。详见 [多引擎与沙箱队列](docs/guide/sandbox-engines.md)。

## 安全设计

- **后端不对外暴露**：Docker Compose 只映射 Web 的 `3000` 端口；控制面 `8080` 仅在容器网络中可见，并要求除 `/healthz` 外的请求携带 `X-Internal-Token`。
- **管理员认证**：密码使用 PBKDF2-SHA256 加盐存储；登录和 2FA 校验失败会触发临时锁定。
- **TOTP 2FA**：兼容标准认证器，开启后签发 8 个一次性恢复码；会话保存在 HttpOnly Cookie 中。
- **Runner 隔离**：每个 Runner 使用独立 Bearer Token，后端只保存其哈希，Runner 无法调用管理员接口。
- **插件凭据管理**：插件变量按插件隔离；密文由控制面加密保存，执行时不会注入主系统的模型密钥或管理员密码。

生产部署时至少应做到：

1. 替换 `INTERNAL_API_TOKEN` 与 `ADMIN_PASSWORD`；
2. 在 Nginx、Caddy 或 Traefik 后启用 HTTPS，并设置 `COOKIE_SECURE=true`；
3. 为 `scout_data` 卷做定期备份；
4. 首次登录后立即启用 TOTP 2FA。

## 本地开发与测试

后端：

```bash
uv sync
uv run ruff check src tests
uv run pytest -v
```

单次命令行巡查与配置校验：

```bash
uv run inno-scout validate --config config/targets.yaml
uv run inno-scout run --config config/targets.example.yaml --mock-ai --dry-run
```

Web 控制台：

```bash
cd web
npm install
SCOUT_API_URL=http://localhost:8080 npm run dev
```

若后端设置了 `INTERNAL_API_TOKEN`，本地运行 Next.js 时也需要同时传入相同的 `INTERNAL_API_TOKEN`。

本地预览文档站：

```bash
cd docs
npm install
npm run docs:dev
```

## 部署（脚本 / pipeline）

`scripts/deploy.sh` 封装了完整的远程部署流程，本地或任何 CI pipeline 都可以直接调用：

```bash
# 构建镜像 → docker save → 上传服务器 → 备份旧版本与 DB → 切换代码 → docker load → up -d → 健康检查
DEPLOY_HOST=10.234.8.77 SSH_KEY=~/.ssh/id_ed25519 ./scripts/deploy.sh
# 本地临时用（需要 sshpass）
DEPLOY_HOST=10.234.8.77 SSH_PASS=xxx SUDO_PASS=xxx ./scripts/deploy.sh
```

流程：

1. 构建机执行 `docker compose build scout web` → `docker save` 两个镜像 → `git archive HEAD` 打包当前提交（服务器无需访问镜像仓库、也无需在服务器上 build）；
2. SSH/SCP 上传代码包、镜像 tar 与 `scripts/deploy-remote.sh`；
3. 服务器端（`deploy-remote.sh`）：解包到 `<dir>.next-<commit>` → 带入服务器本地 `.env` / `config/targets.yaml` / `docker-compose.yml`（均不入库）→ 备份 SQLite（共享卷内 `scout_state.db`）→ 原子切换目录（旧版保留为 `<dir>.prev-<old>-<ts>`）→ `docker load` → `docker compose up -d`；
4. 健康检查：`http://localhost:3010/login` 期望 200、`/api/sandbox/queue` 未登录期望 401。

常用环境变量：`DEPLOY_HOST`（必需）、`DEPLOY_USER`、`DEPLOY_PORT`、`DEPLOY_PATH`、`SSH_KEY` / `SSH_PASS`、`SUDO_PASS`、`SANDBOX_VOLUME`、`SKIP_BUILD=1`、`SKIP_VERIFY=1`（详见脚本头部注释）。

## 项目结构

```text
src/inno_scout/
  analyzer/      PydanticAI 巡查研判与规则模拟
  collectors/    HTTP 健康与安全采集器
  runners/       Target Runner 注册表与客户端
  plugins/       插件模型、存储与脚本执行器
  knowledge/     Obsidian 风格知识管理（KnowledgeStore / KnowledgeExtractor / 挂载解析）
  engines/       Codex / Claude Code CLI 无头适配层与探测
  projects/      项目、Intake/Plan Agents、沙箱执行器与有界并发队列（sandbox.py）
  notifiers/     飞书与通用 Webhook
  auth/          登录、会话与 TOTP 2FA
  web/           FastAPI 控制面与调度器
web/             Next.js 15 控制台
docs/            VitePress 文档
tests/           后端测试
config/          巡查目标 YAML 示例
```

## 文档

- [快速开始](https://mapinxue.github.io/inno-scout/guide/getting-started)
- [系统架构](https://mapinxue.github.io/inno-scout/guide/architecture)
- [Target Runner](https://mapinxue.github.io/inno-scout/guide/runners)
- [自定义插件](https://mapinxue.github.io/inno-scout/guide/plugins)
- [知识管理](https://mapinxue.github.io/inno-scout/guide/knowledge)
- [多引擎与沙箱队列](https://mapinxue.github.io/inno-scout/guide/sandbox-engines)
- [安全与 2FA](https://mapinxue.github.io/inno-scout/guide/security)

## 当前边界

- 当前是单管理员、无 RBAC 的自托管控制台，适合小团队内部使用。
- 状态存储与调度器使用 SQLite；建议只运行一个控制面实例，并持久化数据库卷。
- 定时巡查目前内置 HTTP 健康检查与基础安全巡查；自定义插件尚未接入调度器。
