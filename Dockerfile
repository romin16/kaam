FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    KAAM_HOST=0.0.0.0 \
    KAAM_PORT=8000 \
    KAAM_DB_PATH=/app/data/kaam.db \
    KAAM_ARTIFACTS_DIR=/app/data/artifacts

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir uv \
    && uv sync --frozen --no-dev

COPY kaam/ ./kaam/
COPY config/ ./config/
COPY static/ ./static/

RUN useradd --create-home --shell /usr/sbin/nologin kaam \
    && mkdir -p /app/data/artifacts \
    && chown -R kaam:kaam /app/data

USER kaam

EXPOSE 8000

CMD ["sh", "-c", "exec .venv/bin/uvicorn kaam.app:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips=*"]
