FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MODE=local \
    TIMEZONE=Asia/Karachi \
    DB_PATH=/app/data/smart_exam_planner.db \
    RUNS_DIR=/app/data/runs \
    LOG_DIR=/app/data/logs

WORKDIR /app

COPY requirements.txt .
RUN pip install --default-timeout=120 --retries 10 -r requirements.txt

COPY . .

RUN mkdir -p /app/data/runs /app/data/logs

EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health')"

CMD ["streamlit", "run", "app.py", "--server.port=8501", "--server.address=0.0.0.0", "--server.headless=true"]
