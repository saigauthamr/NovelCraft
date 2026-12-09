# Stage 1: Build React Web UI
FROM node:22-alpine AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: Python 3.12 + uv Runtime
FROM python:3.12-slim AS runtime
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_SYSTEM_PYTHON=1 \
    NOVELCRAFT_IN_DOCKER=1 \
    NOVELCRAFT_DATA_DIR=/data/novelcraft \
    NOVELCRAFT_PROJECTS_DIR=/projects

RUN apt-get update && apt-get install -y --no-install-recommends git curl \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv

COPY pyproject.toml README.md LICENSE NOTICE ./
COPY src/ ./src/
RUN uv pip install --system .

COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

RUN mkdir -p /data/novelcraft /projects
EXPOSE 8000

CMD ["novelcraft", "serve", "--host", "0.0.0.0", "--port", "8000"]
