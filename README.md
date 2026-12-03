# inno-scout

面向内部服务的 AI 自动化巡查机器人（聚焦 **服务健康** 与 **基础安全**）。

## 核心架构

```text
Targets YAML ──▶ Collectors (并发采集: Health / Security)
                      │
                      ▼
                 Observations (标准化客观观测)
                      │
                      ▼
                 AI Analyzer (OpenAI 兼容协议 -> 结构化 PatrolReport)
                      │
                      ▼
                 StateStore (SQLite 巡查记录 + 指纹冷却去重)
                      │
                      ▼
                 Notifiers (飞书交互卡片 / 通用 JSON Webhook)
```

## 快速开始

### 方式一：Docker Compose（推荐）

```bash
# 1. 准备配置文件与环境变量
cp .env.example .env
cp config/targets.example.yaml config/targets.yaml

# 2. 先单次试跑验证（无需 LLM Key，不发群告警）
docker compose run --rm scout run --config /app/config/targets.yaml --dry-run --mock-ai

# 3. 启动后端巡查服务 + Next.js 前端控制台
docker compose up -d --build

# 前端控制台: http://localhost:3000
# 后端 8080 仅限 Docker 内网由 Next.js 携带 INTERNAL_API_TOKEN 代理访问，不对外暴露

# 查看巡查日志
docker compose logs -f scout web
```

### 方式二：本地 `uv` 开发运行

```bash
# 1. 安装依赖
uv sync

# 2. 复制环境变量和巡查目标配置
cp .env.example .env
cp config/targets.example.yaml config/targets.yaml

# 3. 校验配置文件
uv run inno-scout validate --config config/targets.yaml

# 4. 本地试跑（Mock AI + Dry-run，无需填任何 Key）
uv run inno-scout run --config config/targets.yaml --dry-run --mock-ai

# 5. 启动常驻定时巡查
uv run inno-scout serve --config config/targets.yaml --interval 15
```

## 目录结构

- `src/inno_scout/collectors/`：采集层，按 `BaseCollector` 扩展新的巡查维度（如 Prometheus、日志、K8s、数据库等）
- `src/inno_scout/analyzer/`：AI 研判层，支持任意 OpenAI 兼容模型（OpenAI / DeepSeek / 豆包 / 内部网关）及本地 Mock 模式
- `src/inno_scout/state/`：SQLite 状态存储与告警冷却去重
- `src/inno_scout/notifiers/`：飞书自定义机器人卡片（支持加签）与通用 Webhook
- `src/inno_scout/runner.py`：巡查编排引擎
- `src/inno_scout/cli.py`：命令行入口
