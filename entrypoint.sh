#!/bin/sh
set -e
# Apply any pending database migrations on every start
python manage.py migrate --noinput
exec "$@"
