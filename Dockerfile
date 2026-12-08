FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements-render.txt .
RUN pip install --no-cache-dir -r requirements-render.txt
COPY encoder.py .
COPY render_benchmark.py .
EXPOSE 10000
CMD ["sh","-c","uvicorn render_benchmark:app --host 0.0.0.0 --port \${PORT:-10000}"]
