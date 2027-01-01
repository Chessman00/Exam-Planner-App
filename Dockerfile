# Smart Exam Planner container image
#
# Default build (fast, offline-minimal for MODE=local):
#   docker build -t smart-exam-planner:latest .
#
# Cloud / AWS build (includes boto3 + psycopg from requirements-aws.txt):
#   docker build --build-arg INSTALL_AWS=true -t smart-exam-planner:aws .
#
# Standalone worker container (for ECS / EC2 / docker-compose.aws.yml):
#   Override the container command to: ["python", "worker.py"]
#   (and disable the HTTP /api/health healthcheck on worker-only containers).

FROM python:3.11-slim

ARG INSTALL_AWS=false

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MODE=local \
    PUBLIC_DEMO=true \
    TIMEZONE=Asia/Karachi \
    DB_PATH=/app/data/smart_exam_planner.db \
    RUNS_DIR=/app/data/runs \
    LOG_DIR=/app/data/logs \
    LOG_TO_STDOUT=false \
    WORKER_CONCURRENCY=1 \
    JOB_TIMEOUT_SECONDS=600 \
    HOST=0.0.0.0 \
    PORT=8000

WORKDIR /app

COPY requirements.txt requirements-aws.txt* ./
RUN pip install --default-timeout=120 --retries 10 -r requirements.txt \
    && if [ "$INSTALL_AWS" = "true" ]; then \
         pip install --default-timeout=120 --retries 10 -r requirements-aws.txt; \
       fi

COPY . .

RUN mkdir -p /app/data/runs /app/data/logs

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/api/health')"

# Default command runs the web ASGI server.
# For decoupled worker containers, override CMD to: ["python", "worker.py"]
CMD ["sh", "-c", "uvicorn server:app --host 0.0.0.0 --port ${PORT:-8000}"]
