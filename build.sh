#!/usr/bin/env bash
set -o errexit

python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python manage.py collectstatic --no-input

if [[ -n "${MIGRATION_DATABASE_URL:-}" ]]; then
  export DATABASE_URL="$MIGRATION_DATABASE_URL"
fi
python manage.py migrate --no-input
python manage.py bootstrap_superuser
