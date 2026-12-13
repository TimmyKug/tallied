# Tallied container image: the API, the worker and the MCP server share it; the command
# decides which runs. See deploy/compose.yaml.

FROM node:24-alpine AS frontend
WORKDIR /src
RUN corepack enable
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
RUN pnpm build

FROM python:3.13-slim AS backend
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --extra mcp --extra traderepublic --no-install-project
COPY backend/ ./
RUN uv sync --frozen --no-dev --extra mcp --extra traderepublic

FROM python:3.13-slim
RUN useradd --system --uid 10001 --home-dir /app tallied
COPY --from=backend /app /app
COPY --from=frontend /src/dist /app/frontend
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    TALLIED_FRONTEND_DIR=/app/frontend
WORKDIR /app
USER tallied
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/meta')"
CMD ["tallied", "serve", "--host", "0.0.0.0", "--port", "8000", "--migrate"]
