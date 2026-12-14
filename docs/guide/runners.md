# Target Runner 执行节点

当你的目标服务部署在**隔离内网、私有 VPC 或 K8s 集群**中（无公网 IP、控制面无法直连）时，可以通过 **Target Runner** 实现安全穿透。

## 工作原理（Pull 模式）

Target Runner 采用 **单向出网拉取模式**，目标内网**无需开放任何入站端口**：

1. **心跳上报**：Runner 定时向控制面发送 `POST /api/runner-agent/heartbeat`，上报主机名、版本与采集能力；
2. **拉取任务**：Runner 调用 `POST /api/runner-agent/poll` 原子领取分配给自己的待执行巡查任务；
3. **就地采集**：Runner 在目标内网并发执行健康探针与 TLS/安全头巡查；
4. **回传研判**：Runner 通过 `POST /api/runner-agent/tasks/{task_id}/report` 上报客观 `Observation[]`，由控制面统一调用 PydanticAI 研判、持久化历史并发送飞书/Webhook 告警。

## 快速部署一个 Target Runner

### 1. 在控制面注册节点

1. 登录 Web 控制台，点击左侧栏 **节点 (Runners)**；
2. 点击 **注册 Runner**，输入节点名称（如 `prod-vpc-shanghai`）；
3. 弹窗会生成一次性明文 Token（`isr_...`，后端仅存 SHA-256 哈希）与可直接复制的启动命令。

### 2. 在目标内网启动

**方式一：Docker 一键启动（推荐，复用 `inno-scout:latest` 镜像）**

```bash
docker run -d \
  --name inno-scout-runner-prod \
  --restart unless-stopped \
  inno-scout:latest runner \
  --server https://你的控制面地址 \
  --token isr_你的RunnerToken
```

**方式二：Python CLI 启动**

```bash
uv run inno-scout runner \
  --server http://localhost:3000 \
  --token isr_你的RunnerToken \
  --poll-seconds 10
```

启动几秒后，控制台 **节点 (Runners)** 列表中该节点状态会自动变为绿点 **在线**。

### 3. 将项目绑定到该 Runner

进入项目的 **AI 引导与行程配置 → 第 3 步（行程限定与通知）**，在 **执行节点（Target Runner）** 下拉框中选择该 Runner 并保存即可。
