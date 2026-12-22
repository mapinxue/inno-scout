#!/usr/bin/env bash
# =============================================================================
# inno-scout 一键部署脚本（本地 / CI pipeline 通用，无第三方依赖）
#
# 流程：
#   1. docker compose build scout web 并 docker save 两个镜像
#   2. git archive HEAD 打包当前提交
#   3. 通过 SSH 上传：代码包 + 两个镜像 tar + deploy-remote.sh
#   4. 服务器端：备份旧目录与 DB → 切换代码目录 → docker load → docker compose up -d
#   5. 健康检查（:3010/login 200、/api/sandbox/queue 未登录 401）
#
# 必需环境变量：
#   DEPLOY_HOST        服务器地址（如 10.234.8.77）
#
# 可选环境变量：
#   DEPLOY_USER        SSH 用户（默认 nxdlsjy）
#   DEPLOY_PORT        SSH 端口（默认 22）
#   DEPLOY_PATH        服务器部署目录（默认 /home/<DEPLOY_USER>/inno-scout）
#   SSH_KEY            SSH 私钥路径（pipeline 推荐；不设置则用 ssh-agent / 默认密钥）
#   SSH_PASS           SSH 密码（需要本机有 sshpass；本地临时用，pipeline 建议 SSH_KEY）
#   SUDO_PASS          服务器 sudo 密码（远程用户在 docker 组时可留空）
#   SANDBOX_VOLUME     沙箱共享卷名（默认 inno-scout_scout_data，用于备份 DB）
#   SKIP_BUILD=1       跳过构建，直接导出本地已有镜像
#   SKIP_VERIFY=1      跳过健康检查
#
# 示例（pipeline，密钥登录）：
#   DEPLOY_HOST=10.234.8.77 SSH_KEY=/path/to/id_ed25519 ./scripts/deploy.sh
#
# 示例（本机，密码登录）：
#   DEPLOY_HOST=10.234.8.77 SSH_PASS=xxx SUDO_PASS=xxx ./scripts/deploy.sh
# =============================================================================
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

DEPLOY_HOST="${DEPLOY_HOST:?请先设置 DEPLOY_HOST（部署目标服务器地址）}"
DEPLOY_USER="${DEPLOY_USER:-nxdlsjy}"
DEPLOY_PORT="${DEPLOY_PORT:-22}"
DEPLOY_PATH="${DEPLOY_PATH:-/home/${DEPLOY_USER}/inno-scout}"
SANDBOX_VOLUME="${SANDBOX_VOLUME:-inno-scout_scout_data}"
COMMIT="$(git rev-parse --short HEAD)"
TS="$(date +%Y%m%d-%H%M%S)"
STAGE="$(mktemp -d)"
REMOTE_TMP="/tmp/inno-scout-deploy-${COMMIT}-${TS}"
TARGET="${DEPLOY_USER}@${DEPLOY_HOST}"

cleanup() { rm -rf "$STAGE"; }
trap cleanup EXIT

log() { printf '[deploy] %s\n' "$*"; }

# ---- SSH / SCP 封装 ----
SSH_OPTS=(-p "$DEPLOY_PORT" -o StrictHostKeyChecking=accept-new)
SCP_OPTS=(-P "$DEPLOY_PORT" -o StrictHostKeyChecking=accept-new)
if [[ -n "${SSH_KEY:-}" ]]; then
  SSH_OPTS+=(-i "$SSH_KEY")
  SCP_OPTS+=(-i "$SSH_KEY")
fi
if [[ -n "${SSH_PASS:-}" ]]; then
  command -v sshpass >/dev/null || { echo "SSH_PASS 需要本机安装 sshpass" >&2; exit 1; }
  export SSHPASS="$SSH_PASS"
  SSH=(sshpass -e ssh "${SSH_OPTS[@]}")
  SCP=(sshpass -e scp "${SCP_OPTS[@]}")
else
  SSH=(ssh "${SSH_OPTS[@]}")
  SCP=(scp "${SCP_OPTS[@]}")
fi

log "目标 ${TARGET}:${DEPLOY_PATH}  commit=${COMMIT}  ts=${TS}"

# ---- 1. 构建镜像 ----
if [[ "${SKIP_BUILD:-0}" == "1" ]]; then
  log "[1/5] 跳过构建（SKIP_BUILD=1）"
else
  log "[1/5] docker compose build scout web"
  docker compose build scout web
fi

# ---- 2. 导出产物 ----
log "[2/5] docker save 镜像 + git archive 代码包"
docker save -o "$STAGE/img_scout.tar" inno-scout:latest
docker save -o "$STAGE/img_web.tar" inno-scout-web:latest
git archive --format=tar.gz -o "$STAGE/release.tar.gz" HEAD
cp "$ROOT/scripts/deploy-remote.sh" "$STAGE/deploy-remote.sh"

# ---- 3. 上传 ----
log "[3/5] 上传产物 → ${TARGET}:${REMOTE_TMP}"
"${SSH[@]}" "$TARGET" "mkdir -p '$REMOTE_TMP'"
"${SCP[@]}" "$STAGE/release.tar.gz" "$STAGE/img_scout.tar" "$STAGE/img_web.tar" "$STAGE/deploy-remote.sh" "$TARGET:$REMOTE_TMP/"

# ---- 4. 服务器端部署 ----
log "[4/5] 服务器端部署（备份 → 换码 → docker load → up -d）"
"${SSH[@]}" "$TARGET" \
  "REMOTE_TMP='$REMOTE_TMP' DEPLOY_PATH='$DEPLOY_PATH' SANDBOX_VOLUME='$SANDBOX_VOLUME' COMMIT='$COMMIT' TS='$TS' SUDO_PASS='${SUDO_PASS:-}' bash '$REMOTE_TMP/deploy-remote.sh'"

# ---- 5. 验证 ----
if [[ "${SKIP_VERIFY:-0}" == "1" ]]; then
  log "[5/5] 跳过健康检查（SKIP_VERIFY=1）"
else
  log "[5/5] 健康检查（服务器本机 :3010）"
  "${SSH[@]}" "$TARGET" "curl -fsS -o /dev/null -w 'login_http=%{http_code}\n' http://localhost:3010/login; curl -s -o /dev/null -w 'sandbox_queue_unauth_http=%{http_code}\n' http://localhost:3010/api/sandbox/queue"
fi

log "部署完成 commit=${COMMIT}"
