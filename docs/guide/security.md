# 安全隔离与 2FA 认证

`inno-scout` 面向内部基础设施与敏感服务巡查，默认按**纵深防御**原则构建。

## 1. 后端 8080 端口绝对隔离

- **网络层封死**：`docker-compose.yml` 中 `scout` 后端容器仅声明 `expose: ["8080"]`，不映射任何宿主机端口，外部网络与宿主机均无法直连 `8080`；
- **应用层 `X-Internal-Token` 校验**：FastAPI 中间件对除 `/healthz` 外的所有路径强制校验 `X-Internal-Token`（`hmac.compare_digest` 恒定时间比对），未携带或错误一律返回 `403 Forbidden`；
- **公开文档关闭**：开启 `INTERNAL_API_TOKEN` 后，自动禁用公开的 `/docs` 与 `/openapi.json`；
- **严格 CORS**：仅放行配置的 `ALLOWED_ORIGINS`（默认 `3000` 前端来源）。

## 2. 管理员登录与 TOTP 2FA

- **密码存储**：使用 `PBKDF2-SHA256`（260,000 次迭代 + 16 字节随机盐）哈希落库；
- **会话安全**：Next.js 服务端代理收到后端 `session_token` 后写入 `HttpOnly; SameSite=Lax` Cookie，并从返回给浏览器的 JSON 中剥离原始 Token（前端 JS 无法读取，防 XSS 窃取）；数据库仅存储 Token 的 SHA-256 哈希；
- **防暴力破解**：同一账号连续登录或 2FA 校验失败 5 次，自动锁定 15 分钟；
- **标准 TOTP 2FA（RFC 6238）**：
  - 兼容 Google Authenticator / 1Password / 微软 Authenticator / 飞书安全中心；
  - 绑定时实时生成 SVG 二维码，验证通过后签发 **8 个一次性恢复码**（加盐哈希存储）；
  - 记录 `last_totp_step` 防重放，同一 30 秒时间片内的动态码不可重复使用。

## 3. Runner 与插件权限隔离

- **Target Runner**：使用独立签发的 `Bearer isr_...` Token（SHA-256 哈希存库），仅可访问 `/api/runner-agent/*` 心跳/领任务/上报接口，无法访问管理员接口与其他项目数据；
- **插件沙箱**：每次执行创建独立临时目录、限制超时时间，并通过环境变量白名单确保插件代码无法读取主系统的 `LLM_API_KEY`、`INTERNAL_API_TOKEN` 与管理员密码。

## 生产部署建议

1. 修改 `.env` 中的 `INTERNAL_API_TOKEN` 与 `ADMIN_PASSWORD` 为高强度随机值；
2. 前置 HTTPS 反向代理（如 Nginx / Caddy / Traefik），并在 `.env` 中设置 `COOKIE_SECURE=true`；
3. 首次登录后立即绑定 TOTP 2FA 并离线备份 8 个恢复码。
