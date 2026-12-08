#!/bin/sh
set -eu

# Compose waits for PostgreSQL and Redis before starting this service.

# A schema that does not match the models is the most common way this stack
# fails, and the two causes need different answers -- so name both here rather
# than letting migrate or the first query report it obscurely.
if ! python manage.py makemigrations --check --dry-run >/tmp/unmigrated 2>&1; then
    echo "Models have changes with no migration:" >&2
    cat /tmp/unmigrated >&2
    echo "" >&2
    echo "Run: docker compose run --rm backend python manage.py makemigrations" >&2
    echo "then commit the generated files." >&2
    exit 1
fi

if ! python manage.py migrate --noinput; then
    echo "" >&2
    echo "Migrations could not be applied to this database." >&2
    echo "There is no path forward from a database created before the migration" >&2
    echo "squash, including any created by the retired staged engine. Replace it:" >&2
    echo "" >&2
    echo "  docker compose down -v && docker compose up -d" >&2
    echo "" >&2
    echo "That discards the local playground's data, which is seeded on start." >&2
    exit 1
fi

python manage.py collectstatic --noinput
python manage.py seed_local_demo
exec python manage.py runserver 0.0.0.0:8000 --noreload
