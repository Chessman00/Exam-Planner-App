FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MODE=local \
    PUBLIC_DEMO=true \
    TIMEZONE=Asia/Karachi \
    DB_PATH=/app/data/smart_exam_planner.db \
    RUNS_DIR=/app/data/runs \
    LOG_DIR=/app/data/logs \
    HOST=0.0.0.0 \
    PORT=8000

WORKDIR /app

COPY requirements.txt .
RUN pip install --default-timeout=120 --retries 10 -r requirements.txt

COPY . .

RUN mkdir -p /app/data/runs /app/data/logs

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/api/health')"

CMD ["sh", "-c", "uvicorn server:app --host 0.0.0.0 --port ${PORT:-8000}"]
