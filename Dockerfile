FROM python:3.12-slim

LABEL org.opencontainers.image.title="StashNode" \
      org.opencontainers.image.description="Self-hosted Instagram, X, TikTok, Facebook & YouTube media downloader" \
      net.unraid.docker.icon="/icon.png" \
      com.nextloom.icon="/stashnode.png"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DOWNLOADS_DIR=/app/downloads \
    CONFIG_DIR=/app/config \
    DATA_DIR=/app/data     DENO_DIR=/app/data/deno     XDG_CACHE_HOME=/app/data/cache

# yt-dlp needs a JavaScript runtime for YouTube.
COPY --from=denoland/deno:bin-2.9.8 /deno /usr/local/bin/deno

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg gosu \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY entrypoint.sh /entrypoint.sh
RUN sed -i 's/\r$//' /entrypoint.sh && chmod +x /entrypoint.sh

# Same number as app/version.py (tests/test_version.py checks it); Docker panels show it.
LABEL org.opencontainers.image.version="1.7.0"

EXPOSE 8484

HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8484/health', timeout=5)"]

ENTRYPOINT ["/entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8484", "--workers", "1"]
