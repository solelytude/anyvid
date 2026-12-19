FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/app/data

# FFmpeg/FFprobe are used for encoding. Railway CLI is used only to read
# workspace billing-period usage when an authorized user runs /monthly.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates curl bash \
    && rm -rf /var/lib/apt/lists/* \
    && curl -fsSL https://railway.com/install.sh -o /tmp/railway-install.sh \
    && bash /tmp/railway-install.sh --yes --bin-dir /usr/local/bin \
    && rm -f /tmp/railway-install.sh

WORKDIR /app

COPY requirements.txt .
RUN python -m pip install --no-cache-dir --upgrade pip \
    && python -m pip install --no-cache-dir -r requirements.txt

COPY . .

RUN useradd --create-home --uid 10001 app \
    && mkdir -p /app/data \
    && chown -R app:app /app

USER app

CMD ["python", "run_bots.py"]
