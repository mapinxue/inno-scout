# 插件管理系统 (Python & TypeScript)

插件管理系统让你无需修改核心代码，即可通过浏览器在线编写、配置、测试自定义巡查或集成脚本。

## 三大核心组成部分

### 1. `plugin.md`（插件契约文档）
每个插件都包含独立的 `plugin.md` 文档，用于清晰描述：
- 插件职责与适用场景；
- 需要配置哪些环境变量（如 `TARGET_API_KEY`、`PROMETHEUS_URL`）；
- 输入（`PLUGIN_INPUT_JSON`）与标准输出 JSON 格式约定。

### 2. 环境变量管理（密文 + 明文）
每个插件拥有独立的环境变量列表，支持两种模式：
- **敏感密文（Secret，默认勾选）**：采用认证加密（SHA-256 流加密 + HMAC-SHA256）持久化存库，前端仅展示脱敏掩码（如 `sk-******999`），适合 API Key / Token；
- **普通明文（Plain）**：界面明文可见，适合 `BASE_URL`、`REGION`、`TIMEOUT` 等普通配置。

::: warning 环境变量严格隔离
执行插件子进程时，系统使用白名单构造隔离 `env`：**仅注入该插件自己的环境变量与 `PLUGIN_INPUT_JSON`**，绝不会把主系统的 `LLM_API_KEY`、`INTERNAL_API_TOKEN` 或 `ADMIN_PASSWORD` 透传给插件脚本。
:::

### 3. Python & TypeScript 双运行环境
后端容器内置双语言运行时，打开 **插件 (Plugins)** 页面顶部即可实时查看环境探针状态：
- **Python 3.12 (`main.py`)**：使用控制面虚拟环境直接执行；
- **TypeScript / Node 22 (`main.ts`)**：通过 `node --experimental-strip-types` 原生零依赖运行 `.ts` 文件。

## 脚本编写约定

- 通过环境变量读取配置与测试入参（`PLUGIN_INPUT_JSON`）；
- 将结构化 JSON 结果打印到 `stdout`，执行器会自动解析并在前端高亮展示；
- 默认单次执行超时保护（可配置 3~120 秒），超时自动终止子进程。

### Python 示例

```python
import json
import os

payload = json.loads(os.environ.get("PLUGIN_INPUT_JSON") or "{}")
api_key = os.environ.get("TARGET_API_KEY", "")

print(json.dumps({
    "ok": True,
    "received_url": payload.get("url"),
    "has_key": bool(api_key),
}))
```

### TypeScript 示例

```ts
const input = JSON.parse(process.env.PLUGIN_INPUT_JSON || "{}");
const token = process.env.CUSTOM_AUTH_TOKEN || "";

console.log(
  JSON.stringify({
    ok: true,
    received_url: input.url,
    has_token: Boolean(token),
  })
);
```
