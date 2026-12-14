# inno-scout

面向内部服务的 **多项目无人值守 AI Agent 巡查平台**（Control Plane + Target Runner + Plugins + PydanticAI）。

📖 **在线文档**：https://mapinxue.github.io/inno-scout/

---

## 核心特性

- **多项目无人值守闭环（Auto-Loop）**
  - 新建项目 → 描述目标 → **AI 信息索取（Intake）** → 填写信息 → **AI 定制行程与输出规范** → 人工限定与通知配置 → 24/7 自动值守。
- **Control Plane + Target Runner（内网穿透 Pull 架构）**
  - 支持 **本地控制面直连** 与 **远程 Target Runner** 两种执行模式；
  - 远程 Runner 部署在目标内网/VPC/K8s 中，**单向出网**拉取任务并上报观测（无需开放入站端口），复用同一份 `inno-scout` 镜像一条 `docker run` 即可上线。
- **插件管理系统（Plugins）**
  - **环境变量管理**：支持密文（加密存储 + 界面脱敏，适合 API Key / Token）与明文配置，子进程白名单隔离注入；
  - **`plugin.md` 契约文档**：定义插件功能、依赖环境变量与 AI 契约；
  - **Python 3.12 & TypeScript (Node 22) 双运行环境**：内置隔离沙箱与前端在线试跑。
- **PydanticAI 底层驱动**
  - 原生 `Agent` + `output_type` 自动结构化校验与重试 + Tool Calling；
  - 支持 DeepSeek 官方、OpenAI、豆包等任意 OpenAI 兼容协议，支持 `MOCK_AI=true` 本地规则调试。
- **纵深安全与双因素认证（2FA）**
  - **8080 端口绝对不对外暴露**：仅 Docker 内网可见 + Next.js 服务端自动注入 `X-Internal-Token`；
  - **登录与 TOTP 2FA**：`PBKDF2-SHA256`、`HttpOnly` Cookie、防爆破锁定、标准认证器扫码绑定与 8 个一次性恢复码。
- **Next.js 控制台（Sentry 风格纯白蓝系 + 自动中/英 i18n）**
  - 项目大厅、Runners 节点管理、Plugins 工作台、Issue Stream（含 Sparkline 趋势图与 AI 修复建议抽屉）、服务矩阵与历史回溯。

---

## 快速开始（Docker Compose）

```bash
# 1. 准备配置文件
cp .env.example .env
cp config/targets.example.yaml config/targets.yaml

# 2. 在 .env 中填入你的模型 Key（如 DeepSeek 官网）与安全密钥后启动
docker compose up -d --build
```

启动后访问 **http://localhost:3000** 即可进入控制台。完整部署指南、Target Runner 接入与插件开发文档请查阅 [在线文档](https://mapinxue.github.io/inno-scout/)。

---

## 本地开发与测试

```bash
# 后端检查与测试
uv sync
uv run ruff check src tests
uv run pytest -v

# 启动本地 Target Runner
uv run inno-scout runner --server http://localhost:3000 --token <isr_...>

# 本地预览 VitePress 文档站
cd docs && npm install && npm run docs:dev
```
