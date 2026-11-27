# Two-stage build: one image that serves both the API and the Vue app on one URL.

# ---- Stage 1: build the Vue frontend into static files (frontend/dist) ----
FROM node:20-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- Stage 2: the Python app that serves the API + those static files ----
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FRONTEND_DIST=/app/frontend/dist
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/ backend/
COPY --from=web /web/dist frontend/dist

# Run as a normal user, not root.
RUN useradd --create-home appuser && chown -R appuser /app
USER appuser
WORKDIR /app/backend

# Render sets $PORT. One worker with 4 threads fits easily in the free tier's 512 MB RAM.
# PYTHONUNBUFFERED=1 above makes every log line appear in Render's Logs tab immediately.
CMD gunicorn wsgi:app --bind 0.0.0.0:${PORT:-10000} --workers 1 --threads 4 --timeout 60
