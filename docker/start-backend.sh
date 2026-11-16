#!/bin/sh
set -eu

# Compose waits for PostgreSQL and Redis before starting this service.
python manage.py migrate --noinput
python manage.py collectstatic --noinput
python manage.py seed_local_demo
exec python manage.py runserver 0.0.0.0:8000 --noreload
