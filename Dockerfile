# syntax=docker/dockerfile:1

# ---------- Stage 1: build Vue 3 + TypeScript frontend ----------
FROM node:24-alpine AS frontend-build
WORKDIR /web

# pnpm 10 reads the pnpm-workspace.yaml settings used by this repository.
RUN npm install --global pnpm@10.18.0
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile --ignore-scripts
COPY frontend/ ./
RUN pnpm build

# ---------- Stage 2: FastAPI + built static site ----------
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv/app

COPY backend/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
    && rm -f /tmp/requirements.txt

COPY backend/app /srv/app/app
COPY --from=frontend-build /web/dist /srv/static

ARG GITHUB_REPOSITORY=local/between
LABEL org.opencontainers.image.source="https://github.com/${GITHUB_REPOSITORY}" \
      org.opencontainers.image.title="之间 · Between" \
      org.opencontainers.image.description="仅供两位成人伴侣使用的私密探索伴侣（FastAPI + Vue 3 + SQLite）"

RUN useradd --system --uid 10001 --home-dir /nonexistent --shell /usr/sbin/nologin between \
    && mkdir -p /data \
    && chown -R between:between /data /srv/app /srv/static

ENV APP_DATA_DIR=/data \
    APP_DB_PATH=/data/between.sqlite3 \
    APP_STATIC_DIR=/srv/static \
    APP_ENCRYPTION_KEY_FILE=/run/secrets/encryption.key \
    APP_BACKUP_KEY_FILE=/run/secrets/backup.key \
    APP_COOKIE_SECURE=1 \
    APP_TIMEZONE=Asia/Shanghai

USER between
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=3)"

CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--no-access-log"]
