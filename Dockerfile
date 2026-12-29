FROM python:3.13-slim

# Logs appear at once, and no .pyc files are written
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# Install dependencies first (their own cached layer)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Then the application code
COPY . .

# Collect static files at build time. The key is for this one command and is not used again.
RUN DJANGO_SECRET_KEY=build-only python manage.py collectstatic --noinput

# Do not run as root. /data is for uploaded scans: mount a volume there.
RUN useradd --create-home nidaan && mkdir -p /data/media && chown -R nidaan /data
USER nidaan
ENV DJANGO_MEDIA_ROOT=/data/media

EXPOSE 8000

# Production server — NOT runserver
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "2"]
