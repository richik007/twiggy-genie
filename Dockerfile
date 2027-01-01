# One image with everything: web app, API, MCP server and Genie.
# Build:  docker build -t twiggy .        Run: docker compose up --build

# Stage 1: build the React app. Only its finished files go into the final image.
FROM node:22-slim AS web_app_builder
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ .
RUN npm run build

# Stage 2: the Python server.
FROM python:3.15-slim

# No .pyc files in the image; print logs immediately; pip keeps no download cache (smaller image).
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app/backend

# A normal user to run the server: if someone ever broke in through the app, they wouldn't be root.
RUN useradd --create-home --uid 10001 twiggy

# Dependencies first, code second: Docker caches each step, so editing code doesn't reinstall packages.
# The lock file holds exact versions, so today's image and next month's contain the same libraries.
COPY backend/requirements.lock .
RUN pip install -r requirements.lock

COPY --chown=twiggy:twiggy backend/ .
COPY --from=web_app_builder /web/dist /app/frontend/dist

USER twiggy
EXPOSE 8000

# Docker calls this every 30 s to know whether the container is healthy. Kubernetes ignores it and uses its own probes.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.getenv(\"PORT\", \"8000\")}/health', timeout=4)"

CMD ["sh", "start_server.sh"]
