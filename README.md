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

## Login security
- Admin requires password + authenticator-app code (django-two-factor-auth). Sign in at /account/login/;
  /admin/ redirects there. Manage the app and backup codes at /account/two_factor/.
- "Don't ask again on this computer" on the code step skips the code (not the password) for
  30 days in that browser. Changing the password or re-scanning the authenticator forgets
  every remembered computer; clearing that browser's cookies forgets just that one.
- 5 failed logins from one IP address lock that address for 1 hour (django-axes). Locks by IP only,
  so nobody can lock the real user out by typing their username.
- The real visitor IP comes from the rightmost X-Forwarded-For entry that Caddy sets
  (core/middleware.py). This depends on the app being reachable only through Caddy.

Recovery (run in /opt/stack/sites/gbnt):
    docker compose exec app python manage.py axes_reset_ip <ip>          # unlock one address
    docker compose exec app python manage.py axes_reset                  # clear all lockouts
    docker compose exec app python manage.py two_factor_disable <user>   # lost phone and backup codes
    docker compose exec app python manage.py changepassword <user>

Tests: docker compose exec app python manage.py test
