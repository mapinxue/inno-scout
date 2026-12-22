# Stage 1: build virtual environment with uv
# 镜像源约定：ghcr 走南京大学镜像 (ghcr.nju.edu.cn)，Docker Hub 官方库走 docker.1ms.run
FROM ghcr.nju.edu.cn/astral-sh/uv:python3.12-bookworm-slim AS builder

# uv.lock 里锁定的是 files.pythonhosted.org 的 URL，--frozen 会跳过索引覆盖，
# 因此容器内改用清华 PyPI 镜像重新解析（构建阶段产物，不影响仓库里的 uv.lock）
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_DEFAULT_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple \
    UV_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple

WORKDIR /app

# 先安装第三方依赖以充分利用 Docker 层缓存
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --no-dev --no-install-project

# 再拷贝源码并安装项目本身
COPY src ./src
RUN uv sync --no-dev


# Stage 1b: Node.js 22 runtime binary for native TypeScript plugin execution
FROM docker.1ms.run/library/node:22-bookworm-slim AS node_runtime


# Stage 1c: Coding Agent CLI engines (Route B: Codex CLI / Claude Code CLI)
# 使用 npmmirror 镜像源，避免 Docker 构建时拉取 npm 官方源超时
FROM docker.1ms.run/library/node:22-bookworm-slim AS agent_cli

RUN npm config set registry https://registry.npmmirror.com \
    && npm install -g @openai/codex @anthropic-ai/claude-code \
    && CODEX_VERSION=$(node -p "require('/usr/local/lib/node_modules/@openai/codex/package.json').version") \
    && case "$(uname -m)" in aarch64|arm64) CODEX_PLATFORM=linux-arm64 ;; *) CODEX_PLATFORM=linux-x64 ;; esac \
    && npm install -g "@openai/codex-${CODEX_PLATFORM}@npm:@openai/codex@${CODEX_VERSION}-${CODEX_PLATFORM}" \
    && npm cache clean --force


# Stage 1d: Docker CLI（沙箱容器编排用：控制面通过挂载的 docker.sock 拉起一次性沙箱容器）
FROM docker.1ms.run/library/docker:27-cli AS docker_cli


# Stage 2: minimal runtime image
FROM docker.1ms.run/library/python:3.12-slim-bookworm AS runtime

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    STATE_DB_PATH="/app/data/scout_state.db"

WORKDIR /app

COPY --from=node_runtime /usr/local/bin/node /usr/local/bin/node
# 沙箱容器编排：docker CLI（配合 docker-compose 挂载的 /var/run/docker.sock 使用）
COPY --from=docker_cli /usr/local/bin/docker /usr/local/bin/docker

# 路线 B：外部 Coding Agent CLI 引擎（codex / claude），无头调用
COPY --from=agent_cli /usr/local/lib/node_modules /usr/local/lib/node_modules

# 注意：必须用符号链接而不是 COPY 可执行入口——
# Docker 的 COPY --from 会把 symlink 解引用成普通文件；codex 入口脚本要靠自身路径
# 反查 package root 才能解析平台二进制包 @openai/codex-linux-x64。
RUN ln -sf /usr/local/lib/node_modules/@openai/codex/bin/codex.js /usr/local/bin/codex \
    && ln -sf /usr/local/lib/node_modules/@anthropic-ai/claude-code/bin/claude.exe /usr/local/bin/claude \
    && chmod +x /usr/local/lib/node_modules/@openai/codex/bin/codex.js /usr/local/lib/node_modules/@anthropic-ai/claude-code/bin/claude.exe

# 创建非 root 运行用户与持久化目录
# libreoffice-writer-nogui：无头 LibreOffice Writer，把旧版 .doc / RTF 无损转换为 .docx 再交给 MarkItDown
# antiword：约 1MB 的轻量兜底，LibreOffice 转换失败时解析旧版 Word 97-2003 (.doc)
# apt 源切国内镜像（清华），避免国内网络直连 deb.debian.org 失败
RUN sed -i 's|http://deb.debian.org|http://mirrors.tuna.tsinghua.edu.cn|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update && \
    apt-get install -y --no-install-recommends libreoffice-writer-nogui antiword && \
    rm -rf /var/lib/apt/lists/* && \
    groupadd --system scout && \
    useradd --system --gid scout --home /app scout && \
    mkdir -p /app/config /app/data && \
    chown -R scout:scout /app

COPY --from=builder --chown=scout:scout /app/.venv /app/.venv
COPY --from=builder --chown=scout:scout /app/src /app/src
COPY --chown=scout:scout config/targets.example.yaml /app/config/targets.example.yaml

USER scout

EXPOSE 8080

ENTRYPOINT ["inno-scout"]
CMD ["serve", "--config", "/app/config/targets.yaml", "--host", "0.0.0.0", "--port", "8080"]
