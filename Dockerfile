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
# Tesseract = the OCR program used when a PDF's text layer is unreadable (optional OCR challenge).
# English language data comes with it. --no-install-recommends keeps the image small.
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr \
 && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/ backend/
COPY --from=web /web/dist frontend/dist

# Run as a normal user, not root.
RUN useradd --create-home appuser && chown -R appuser /app
USER appuser
WORKDIR /app/backend

# Render sets $PORT. One worker with 4 threads fits easily in the free tier's 512 MB RAM.
# Timeout 120 s: OCR of a scanned page can take a while on the free tier's small CPU.
# PYTHONUNBUFFERED=1 above makes every log line appear in Render's Logs tab immediately.
CMD gunicorn wsgi:app --bind 0.0.0.0:${PORT:-10000} --workers 1 --threads 4 --timeout 120
