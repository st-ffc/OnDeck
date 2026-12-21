FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ONDECK_DATA_DIR=/data \
    ONDECK_MEDIA_DIR=/data/media \
    ONDECK_THUMBS_DIR=/data/thumbs \
    ONDECK_DB_PATH=/data/ondeck.db \
    ONDECK_TIMEZONE=America/Los_Angeles \
    ONDECK_LISTEN_PORT=8080

RUN apt-get update && apt-get install -y --no-install-recommends tzdata curl ffmpeg openssh-client && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server ./server
COPY scripts ./scripts
COPY player ./player
COPY provisioner ./provisioner

RUN mkdir -p /data/media/videos /data/media/images /data/thumbs

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8080/healthz || exit 1

CMD ["uvicorn", "server.main:app", "--host", "0.0.0.0", "--port", "8080"]
