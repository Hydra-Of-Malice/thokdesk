# ThokDesk web service: Python 3.12 slim + uv, runs as a non-root user on $PORT.
# Build:  docker build -t thokdesk .
# Run:    docker run --rm -p 8000:8000 --env-file .env thokdesk
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /uvx /bin/

# ffmpeg converts WhatsApp voice notes (OGG/Opus) for speech recognition and TTS replies.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/app/.venv/bin:$PATH" \
    PORT=8000

WORKDIR /app

# Dependencies first (cached until the lock file changes), then the project itself.
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --frozen --no-dev --extra postgres --extra graph --no-install-project
COPY src ./src
COPY data/seed ./data/seed
COPY data/calibration ./data/calibration
RUN uv sync --frozen --no-dev --extra postgres --extra graph

RUN useradd --create-home --uid 10001 thokdesk \
    && mkdir -p /app/var \
    && chown -R thokdesk:thokdesk /app/var
USER thokdesk

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/health', timeout=4)"

CMD ["sh", "-c", "thokdesk serve --host 0.0.0.0 --port ${PORT}"]
