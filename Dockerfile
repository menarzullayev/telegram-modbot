# Ko'chma: istalgan Docker hostda (Railway, Render, Fly, VPS) ishlaydi
FROM python:3.12-slim

# ffmpeg — video kadrlarini olish uchun
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py .

# moderation.db doimiy bo'lishi uchun volume biriktiring (ixtiyoriy)
CMD ["python", "main.py"]
