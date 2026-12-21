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

## 5. 合同审查（可选）

控制台左侧点击 **合同审查**，上传 `.docx` / `.pdf` / `.txt` / `.md` 合同，选择执行引擎并提交：

- `builtin`：内置 PydanticAI 多专家 Agent；未配置 `LLM_API_KEY` 或 `MOCK_AI=true` 时自动降级为确定性规则引擎；
- `codex` / `claude_code`：镜像内置的 Codex CLI / Claude Code CLI 无头执行，复用 CLI 自身配置的模型网关（可在 `.env` 里设置 `ANTHROPIC_BASE_URL` / `ANTHROPIC_AUTH_TOKEN` / `ANTHROPIC_MODEL`，或用 `CONTRACT_CODEX_MODEL` / `CONTRACT_CLAUDE_MODEL` 覆盖模型）。

审查任务经内置 FIFO 队列排队，最多 `CONTRACT_MAX_CONCURRENT`（默认 `2`）个沙箱并发执行；`CONTRACT_SANDBOX_MODE=auto` 时若 Docker 可用，每个任务在一次性沙箱容器内运行（`docker-compose.yml` 已为 scout 挂载 `/var/run/docker.sock` 与共享 `scout_data` 卷），否则退化为进程内执行。完成后可下载 Markdown 报告与带 Word 批注的 `.docx`。

外部审批流 / OA 触发可配置 `CONTRACT_WEBHOOK_TOKEN`，通过 `POST /api/contracts/webhook/reviews` 携带 `Authorization: Bearer <token>` 提交（创建时可传 `callback_url` 接收完成回调）。更多参数见 `.env.example` 与 [合同审查智能体 v1 实现说明](./contract-review-implementation.md)。
