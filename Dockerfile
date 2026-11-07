FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Collect static files at build time (WhiteNoise serves them)
RUN DJANGO_SECRET_KEY=build-only python manage.py collectstatic --noinput

# /app/media is the mount point for the "media" volume (uploads); creating it here,
# owned by app, makes a new volume start out writable by the app
RUN useradd --create-home app && mkdir -p /app/media && chown -R app /app
USER app

EXPOSE 8000
ENTRYPOINT ["./entrypoint.sh"]
# Threaded workers: a slow upload (or a slow reader) occupies one thread, not a whole worker,
# and no longer trips the worker timeout the way it did with the default sync workers
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--worker-class", "gthread", "--workers", "3", "--threads", "4", "--timeout", "120", "--access-logfile", "-"]
