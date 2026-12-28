# Stage 1: Build React Frontend (platform-independent static bundle)
FROM --platform=$BUILDPLATFORM node:22-alpine AS frontend-builder
WORKDIR /app/frontend
ARG VITE_APP_VERSION=0.0.0-dev
ENV VITE_APP_VERSION=$VITE_APP_VERSION
COPY frontend/package.json ./
RUN npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# Stage 2: FastAPI Runtime + Static Serving
FROM python:3.12-slim
WORKDIR /app

ARG NIOMATE_VERSION=0.0.0-dev
ARG NIOMATE_BUILD_DATE=
ARG NIOMATE_GIT_COMMIT=

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai \
    NIOMATE_DATA_DIR=/app/data \
    NIOMATE_STATIC_DIR=/app/frontend/dist \
    NIOMATE_ADAPTER=nio_app \
    NIOMATE_PORT=8090 \
    NIOMATE_VERSION=$NIOMATE_VERSION \
    NIOMATE_BUILD_DATE=$NIOMATE_BUILD_DATE \
    NIOMATE_GIT_COMMIT=$NIOMATE_GIT_COMMIT

RUN apt-get update && apt-get install -y --no-install-recommends tzdata curl \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY backend/ ./backend/
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

RUN mkdir -p /app/data && \
    printf '{"version":"%s","build_date":"%s","git_commit":"%s"}\n' \
      "$NIOMATE_VERSION" "$NIOMATE_BUILD_DATE" "$NIOMATE_GIT_COMMIT" > /app/version.json

VOLUME ["/app/data"]
EXPOSE 8090

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8090/api/health || exit 1

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8090"]
