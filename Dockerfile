# Ko'chma: istalgan Docker hostda (Railway, Render, Fly, VPS) ishlaydi
FROM python:3.14-slim

# ffmpeg — video kadrlarini olish uchun
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# The bot writes its database next to the code, so /app itself belongs to the user.
RUN useradd --system --uid 10001 --create-home app && mkdir /data && chown app /data
WORKDIR /app
RUN chown app /app
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/usr/local UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache --no-install-project
COPY src ./src
COPY main.py ./

# moderation.db doimiy bo'lishi uchun volume biriktiring (ixtiyoriy)
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3     CMD ["python", "-c", "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/health' % (os.environ.get('MODBOT_HEALTH_PORT') or 8086), timeout=4)"]
USER app
CMD ["python", "main.py"]
