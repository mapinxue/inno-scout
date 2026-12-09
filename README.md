# inno-scout

面向内部服务的 **多项目无人值守 AI Agent 巡查平台**（第一版聚焦 **服务健康** 与 **基础安全** 全天候运维值守）。

基于 **PydanticAI + FastAPI + Next.js + Docker** 构建，让管理员像雇佣一名 24/7 值守员工一样，通过引导式流程快速创建并运行多个独立的 AI 运维巡查项目。

---

## 核心特性

- **多项目无人值守闭环（Auto-Loop）**
  1. **新建项目 & 输入目标**：描述该 AI 员工需要负责的巡查职责；
  2. **AI 信息索取（Intake）**：AI 自动判断并生成需要补充的结构化信息表单；
  3. **AI 行程定制 & 人工限定**：AI 生成定时巡查任务、巡查周期与长期输出规范，人工可自由微调阈值、频率与输出口径；
  4. **连接通知 & 持续值守**：支持项目级 **飞书机器人卡片（含 HMAC-SHA256 加签）** 与 **通用 JSON Webhook**，并内置 SQLite 指纹冷却去重防止告警刷屏。
- **PydanticAI 底层驱动**
  - 原生 `Agent` + `output_type` 强类型结构化输出与自动校验重试；
  - 研判 Agent 内置 `@agent.tool` 工具调用，支持跨维度关联分析；
  - 兼容任意 OpenAI 协议模型（DeepSeek 官方、OpenAI、豆包、内部网关），并支持 `MOCK_AI=true` 本地规则模式联调。
- **开箱即用的健康与安全采集器**
  - `HttpHealthCollector`：可用性、HTTP 状态码、响应延迟预警、可选响应体关键字；
  - `SecurityPostureCollector`：TLS 证书到期天数预警、推荐安全响应头完整性、敏感配置路径暴露检测。
- **纵深安全与双因素认证（2FA）**
  - **8080 内网绝对隔离**：后端容器仅在 Docker 内网 `expose: 8080`，不暴露宿主机端口；所有 `/api/*` 请求必须携带由 Next.js 服务端代理注入的 `X-Internal-Token`；
  - **登录与 TOTP 2FA**：`PBKDF2-SHA256` 密码哈希、`HttpOnly` Session Cookie、防爆破锁定、标准 TOTP 认证器扫码绑定（Google / 1Password / 飞书）、防重放校验与 8 个一次性恢复码。
- **现代化 Next.js 控制台**
  - 纯白蓝系三栏式 Sentry 风格界面：项目管理大厅、3 步 AI 引导配置向导、Issue Stream 列表（含 Sparkline 趋势图与侧滑 AI 修复建议抽屉）、服务矩阵与历史回溯；
  - 完整 **中/英双语 i18n**，默认自动识别浏览器语言（SSR `Accept-Language` + `languagechange` 实时响应），支持顶栏一键切换。

---

## 系统架构

```text
Browser (:3000)
   │  HttpOnly Session Cookie
   ▼
inno-scout-web (Next.js App Router, :3000)
   │  Server-side Proxy (/api/[...path])
   │  自动注入 X-Internal-Token + X-Session-Token
   ▼  (Docker 内部网络，8080 不对外暴露)
inno-scout (FastAPI + Multi-Project Scheduler, :8080)
   ├── AuthService (PBKDF2 + TOTP 2FA + SQLite Sessions)
   ├── ProjectStore & ProjectPlanner (PydanticAI Intake / Plan Agents)
   ├── PatrolRunner (并发采集: Health / Security)
   ├── OpenAIAnalyzer (PydanticAI Patrol Agent + Tools)
   ├── StateStore (SQLite 巡查历史 + 指纹冷却去重)
   └── Notifiers (飞书交互卡片 / 通用 JSON Webhook)
```

---

## 快速开始（Docker Compose 推荐）

### 1. 准备配置文件

```bash
cp .env.example .env
cp config/targets.example.yaml config/targets.yaml
```

编辑 `.env`，配置你的模型 API Key 与安全密钥（以 **DeepSeek 官网** 为例）：

```dotenv
# === AI / LLM (OpenAI 兼容协议) ===
LLM_API_KEY=sk-你的DeepSeek官网Key
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat
MOCK_AI=false

# === 安全配置（请修改为强随机值） ===
INTERNAL_API_TOKEN=replace-with-strong-random-secret
ADMIN_USERNAME=admin
ADMIN_PASSWORD=replace-with-strong-password
```

> 暂不填 `LLM_API_KEY` 时，可将 `MOCK_AI=true` 先以本地规则模式完整体验界面与向导流程。

### 2. 启动双容器

```bash
docker compose up -d --build
```

启动后访问：
- **Web 控制台**：http://localhost:3000（默认使用 `.env` 中配置的管理员账号登录，建议登录后立即在左下角头像 → **设置** 中扫码绑定 2FA）
- **后端 `8080` 端口**：仅限 Docker 内网由 Next.js 代理访问，宿主机与外部网络不可直连。

### 3. 常用运维命令

```bash
# 查看容器状态
docker compose ps

# 查看实时日志
docker compose logs -f scout web

# 修改 .env 后重启生效
docker compose up -d --force-recreate

# 停止服务
docker compose down
```

---

## 本地开发与测试

### 后端（Python `uv`）

```bash
# 安装依赖
uv sync

# 代码检查与单元测试
uv run ruff check src tests
uv run pytest -v

# CLI 单次试跑（不发通知、不消耗 Token）
uv run inno-scout run --config config/targets.yaml --dry-run --mock-ai
```

### 前端（Next.js）

```bash
cd web
npm install
SCOUT_API_URL=http://localhost:8080 INTERNAL_API_TOKEN=你的token npm run dev
```

---

## 项目目录结构

```text
inno-scout/
├── Dockerfile                    # 后端多阶段精简镜像 (uv + python:3.12-slim)
├── docker-compose.yml            # 双容器编排 (scout 内网 8080 + web 3000)
├── pyproject.toml                # Python 依赖与工具配置
├── .env.example                  # 环境变量模板
├── config/
│   └── targets.example.yaml      # CLI 独立运行目标配置示例
├── src/inno_scout/
│   ├── ai/                       # PydanticAI 统一模型工厂
│   ├── analyzer/                 # PydanticAI 巡查研判 Agent + Mock 分析器
│   ├── auth/                     # 管理员认证、PBKDF2、TOTP 2FA 与恢复码
│   ├── collectors/               # 可插拔采集层 (HTTP 健康 / TLS 与安全头)
│   ├── notifiers/                # 飞书交互卡片 & 通用 JSON Webhook
│   ├── projects/                 # 多项目模型、SQLite 存储与 PydanticAI 规划引擎
│   ├── state/                    # SQLite 巡查历史与告警指纹冷却去重
│   ├── web/                      # FastAPI API 服务与多项目无人值守调度器
│   ├── runner.py                 # 核心巡查编排引擎
│   └── cli.py                    # CLI 入口 (run / serve / validate)
├── tests/
│   └── test_smoke.py             # 核心链路、2FA、8080 隔离与多项目向导测试
└── web/                          # Next.js 15 + TypeScript + Tailwind 前端控制台
    ├── Dockerfile                # 前端三阶段 standalone 镜像 (node:22-alpine)
    └── src/
        ├── i18n/                 # 中/英双语词典与自动语言切换 Provider
        ├── middleware.ts         # 路由登录守卫
        └── app/
            ├── api/[...path]/    # 服务端安全代理 (注入 Token & HttpOnly Cookie)
            ├── login/            # 两步登录页 (账密 + TOTP 2FA)
            └── components/       # Sentry 风格三栏壳、项目向导、监控台与 2FA 弹窗
```
