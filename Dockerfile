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

RUN apt-get update && apt-get install -y --no-install-recommends tzdata curl ffmpeg openssh-client openssl && \
    rm -rf /var/lib/apt/lists/* && \
    groupadd -g 1000 ondeck && useradd -u 1000 -g 1000 -m -s /usr/sbin/nologin ondeck

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server ./server
COPY player ./player
COPY provisioner ./provisioner

RUN mkdir -p /data/media/videos /data/media/images /data/thumbs && \
    chown -R ondeck:ondeck /app /data

USER ondeck

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD sh -c 'curl -fsS "http://127.0.0.1:${ONDECK_LISTEN_PORT:-8080}/healthz" || exit 1'

CMD ["sh", "-c", "exec uvicorn server.main:app --host 0.0.0.0 --port ${ONDECK_LISTEN_PORT:-8080} --proxy-headers"]
