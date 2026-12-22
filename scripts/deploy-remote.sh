#!/usr/bin/env bash
# =============================================================================
# inno-scout 服务器端部署脚本（由 scripts/deploy.sh 上传后在目标服务器执行，也可手动单独跑）
#
# 输入（环境变量）：
#   REMOTE_TMP      上传产物目录（release.tar.gz / img_scout.tar / img_web.tar）
#   COMMIT          本次部署的 git 提交（短 sha，用于命名备份与 .deploy-commit 标记）
#   TS              时间戳（备份命名用）
#   DEPLOY_PATH     部署目录（默认 ~/inno-scout；备份放在其父目录）
#   SANDBOX_VOLUME  共享数据卷名（默认 inno-scout_scout_data；用于备份 SQLite）
#   SUDO_PASS       sudo 密码（可选：留空时依次尝试 sudo -n / 直接执行 docker）
#
# 步骤：
#   解包到 <dir>.next-<commit> → 带入服务器本地配置（.env / config/targets.yaml /
#   docker-compose.yml，均不入库）→ 备份 DB 与旧目录 → 原子切换目录 →
#   docker load 两个镜像 → docker compose up -d → 清理上传产物
# =============================================================================
set -euo pipefail

REMOTE_TMP="${REMOTE_TMP:?}"
COMMIT="${COMMIT:?}"
TS="${TS:?}"
DEPLOY_PATH="${DEPLOY_PATH:-$HOME/inno-scout}"
SANDBOX_VOLUME="${SANDBOX_VOLUME:-inno-scout_scout_data}"
SUDO_PASS="${SUDO_PASS:-}"

S() {
  if [[ -n "$SUDO_PASS" ]]; then
    echo "$SUDO_PASS" | sudo -S "$@"
  elif sudo -n true 2>/dev/null; then
    sudo "$@"
  else
    "$@"
  fi
}

PARENT="$(dirname "$DEPLOY_PATH")"
BASE="$(basename "$DEPLOY_PATH")"
NEXT="${BASE}.next-${COMMIT}"
cd "$PARENT"

echo "[remote] 解包 ${COMMIT} → ${NEXT}"
rm -rf "$NEXT"
mkdir -p "$NEXT"
tar -xzf "$REMOTE_TMP/release.tar.gz" -C "$NEXT"

# 保留服务器本地配置（不入库）
if [[ -f "$BASE/.env" ]]; then cp -a "$BASE/.env" "$NEXT/.env"; fi
if [[ -f "$BASE/config/targets.yaml" ]]; then cp -a "$BASE/config/targets.yaml" "$NEXT/config/targets.yaml"; fi
if [[ -f "$BASE/docker-compose.yml" ]]; then cp "$BASE/docker-compose.yml" "$NEXT/docker-compose.yml"; fi

OLD_COMMIT="unknown"
if [[ -f "$BASE/.deploy-commit" ]]; then OLD_COMMIT="$(cat "$BASE/.deploy-commit")"; fi

# 备份 SQLite（来自共享卷）
DB="/var/lib/docker/volumes/${SANDBOX_VOLUME}/_data/scout_state.db"
if S test -f "$DB"; then
  BK="$PARENT/inno-scout-db-before-${COMMIT}-${TS}.sqlite"
  S cp "$DB" "$BK"
  S chown "$(id -un):$(id -gn)" "$BK" || true
  echo "[remote] DB 已备份 → $(basename "$BK")"
fi

# 目录切换（旧目录保留为 <dir>.prev-<old>-<ts>）
PREV="${BASE}.prev-${OLD_COMMIT}-${TS}"
mv "$BASE" "$PREV"
mv "$NEXT" "$BASE"
echo "$COMMIT" > "$BASE/.deploy-commit"
echo "[remote] 目录已切换，旧版 → ${PREV}"

cd "$BASE"
echo "[remote] docker load 镜像"
S docker load -i "$REMOTE_TMP/img_scout.tar" | tail -1
S docker load -i "$REMOTE_TMP/img_web.tar" | tail -1

echo "[remote] docker compose up -d"
S docker compose up -d 2>&1 | tail -8

sleep 5
S docker ps --format '{{.Names}} | {{.Status}} | {{.Ports}}' | grep -E 'inno-scout' || true

rm -rf "$REMOTE_TMP"
echo "[remote] done commit=${COMMIT}"
