FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

# ffmpeg (video/audio) va LibreOffice (hujjat -> PDF)
RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg libreoffice-writer libreoffice-calc fonts-dejavu-core fonts-liberation fontconfig ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt && pip install -U yt-dlp

COPY . .
RUN mkdir -p /app/temp_files

EXPOSE 10000
# MUHIM: 1 ta worker — fon navbati va band-foydalanuvchi holati xotirada saqlanadi
CMD ["sh", "-c", "exec gunicorn app:app --workers 1 --threads 8 --timeout 180 --bind 0.0.0.0:${PORT:-10000}"]
