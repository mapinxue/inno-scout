# Stage 1: build virtual environment with uv
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# 先安装第三方依赖以充分利用 Docker 层缓存
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

# 再拷贝源码并安装项目本身
COPY src ./src
RUN uv sync --frozen --no-dev


# Stage 1b: Node.js 22 runtime binary for native TypeScript plugin execution
FROM node:22-bookworm-slim AS node_runtime


# Stage 2: minimal runtime image
FROM python:3.12-slim-bookworm AS runtime

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    STATE_DB_PATH="/app/data/scout_state.db"

WORKDIR /app

COPY --from=node_runtime /usr/local/bin/node /usr/local/bin/node

# 创建非 root 运行用户与持久化目录
RUN groupadd --system scout && \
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
