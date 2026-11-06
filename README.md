# gbnt.us — Django starter

Runs as two containers: `app` (Django + gunicorn on 127.0.0.1:8201) and `db` (Postgres 17).
Caddy handles HTTPS and proxies to 8201. WhiteNoise serves static files, so Caddy needs no static block.

## First run
    cd /opt/stack/sites/gbnt
    cp .env.example .env && chmod 600 .env
    # fill in DJANGO_SECRET_KEY and POSTGRES_PASSWORD (same password inside DATABASE_URL)
    docker compose up -d --build
    docker compose exec app python manage.py createsuperuser
    curl -s https://gbnt.us/healthz     # -> {"ok": true}

Admin: https://gbnt.us/admin/

## Day to day
    docker compose up -d --build                     # deploy code changes
    docker compose logs -f app                       # watch logs
    docker compose exec app python manage.py shell   # Django shell
    docker compose exec db pg_dump -U gbnt gbnt > backup-$(date +%F).sql

New models: edit core/models.py, run `python manage.py makemigrations` locally
(or `docker compose run --rm app python manage.py makemigrations`), commit the
migration file, rebuild. Migrations apply automatically on container start.
