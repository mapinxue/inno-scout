# 快速开始

本指南帮助你在 3 分钟内通过 Docker Compose 启动 `inno-scout` 控制面与 Web 控制台。

## 前置要求

- Docker 与 Docker Compose v2
- 一个兼容 OpenAI 协议的 LLM API Key（推荐 **DeepSeek 官方**；也可先开启 `MOCK_AI=true` 零成本体验）

## 1. 克隆仓库并初始化配置

```bash
git clone https://github.com/mapinxue/inno-scout.git
cd inno-scout

cp .env.example .env
cp config/targets.example.yaml config/targets.yaml
```

## 2. 配置 `.env`

编辑 `.env`，以接入 **DeepSeek 官方** 为例：

```dotenv
# === AI / LLM (OpenAI 兼容协议) ===
LLM_API_KEY=sk-你的DeepSeek官网Key
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat
MOCK_AI=false

# === 安全配置（生产环境请务必替换为强随机值） ===
INTERNAL_API_TOKEN=replace-with-strong-random-secret
ADMIN_USERNAME=admin
ADMIN_PASSWORD=replace-with-strong-password
SESSION_TTL_HOURS=168
TOTP_ISSUER=inno-scout
```

::: tip 本地无 Key 试跑
如果暂时还没有模型 API Key，可将 `MOCK_AI=true`，系统将自动切换为本地规则分析与规划引擎，完整体验所有页面流程。
:::

## 3. 启动双容器

```bash
docker compose up -d --build
```

查看运行状态：

```bash
docker compose ps
```

正常情况下会看到两个容器处于 `Up` 状态：
- `inno-scout-web`：监听 `0.0.0.0:3000->3000/tcp`（唯一对外入口）
- `inno-scout`：仅暴露内网 `8080/tcp`（不映射宿主机端口）

## 4. 登录控制台并创建第一个 AI 值守项目

1. 浏览器打开 `http://localhost:3000`，使用 `.env` 中配置的管理员账号登录；
2. 建议点击左下角红色头像 → **设置**，绑定 TOTP 2FA 认证器并妥善保存 8 个一次性恢复码；
3. 点击 **新建项目** → 输入项目目标 → 让 AI 索取所需信息 → 填写服务清单 → 人工限定频率、输出规范、执行节点与飞书/Webhook 通知 → 点击 **确认并启动无人值守**！

## 5. 项目执行引擎与沙箱队列（可选）

每个项目都可以在 `.env` 或项目配置中选择执行引擎 `runtime_engine`：

- `builtin`（默认）：内置 PydanticAI 巡查分析器；未配置 `LLM_API_KEY` 或 `MOCK_AI=true` 时自动降级为确定性规则分析器；
- `codex` / `claude_code`：镜像内置的 Codex CLI / Claude Code CLI 无头执行，复用 CLI 自身配置的模型网关（可在 `.env` 里设置 `ANTHROPIC_BASE_URL` / `ANTHROPIC_AUTH_TOKEN` / `ANTHROPIC_MODEL`，或用 `CODEX_MODEL` / `CLAUDE_MODEL` 覆盖模型）。

项目的每次巡查任务经内置 FIFO 队列排队，最多 `SANDBOX_MAX_CONCURRENT`（默认 `2`）个沙箱并发执行；`SANDBOX_MODE=auto` 时若 Docker 可用，每个任务在一次性沙箱容器内运行 `inno-scout project-sandbox`（`docker-compose.yml` 已为 scout 挂载 `/var/run/docker.sock` 与共享 `scout_data` 卷，并自动探测 `/app/data` 挂载卷），否则退化为进程内执行。引擎探测与队列状态可分别通过 `GET /api/engines` 与 `GET /api/sandbox/queue` 查看。知识文件夹（如 `ops/servers`、`sops`、`templates`）通过项目的 `knowledge_mounts` 挂载，详见 [多引擎与沙箱队列](./sandbox-engines.md) 与 [知识管理](./knowledge.md)。
