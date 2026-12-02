# ---------- stage 1: React frontend ----------
FROM node:20-alpine AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---------- stage 2: API + static UI ----------
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    BANKQUERY_STATE_DIR=/tmp/bankquery-state \
    LLM_PROVIDER=auto \
    PORT=8000

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bankquery/ bankquery/
COPY api/ api/
COPY eval/ eval/
COPY --from=frontend /build/dist frontend/dist

# The synthetic bank is generated at build time (deterministic, ~2 s). The app user can read it but not write it:
# a fourth, OS-level layer under the read-only connection and the SQLite authorizer.
RUN python -m bankquery.data_gen && useradd -m -u 1000 appuser \
    && mkdir -p /tmp/bankquery-state && chown -R appuser /tmp/bankquery-state \
    && chmod 0444 data/bank.db && chmod 0555 data
USER appuser

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/api/health')" || exit 1

CMD ["sh", "-c", "uvicorn api.main:app --host 0.0.0.0 --port ${PORT}"]
