# Ko'chma: istalgan Docker hostda (Railway, Render, Fly, VPS) ishlaydi
FROM python:3.14-slim

# ffmpeg — video kadrlarini olish uchun
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/usr/local UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache --no-install-project
COPY src ./src
COPY main.py ./

# moderation.db doimiy bo'lishi uchun volume biriktiring (ixtiyoriy)
CMD ["python", "main.py"]
