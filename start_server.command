#!/bin/bash
set -e
cd "$(dirname "$0")"

on_error() {
    echo
    echo "Server startup failed. Review the error above."
    read -r -p "Press Enter to close this window..."
}
trap on_error ERR

if [ ! -x .venv/bin/python ]; then
    python3 -m venv .venv
fi

if ! .venv/bin/python -c 'import django, asgiref, sqlparse; assert django.get_version() == "5.2.20"' >/dev/null 2>&1; then
    .venv/bin/python -m pip install -r requirements.txt
fi

export APP_ENV="${APP_ENV:-staging}"
.venv/bin/python manage.py migrate
SERVER_PORT="${PORT:-8001}"
echo
echo "${APP_ENV} development server: http://127.0.0.1:${SERVER_PORT}/"
echo "Press Control+C to stop the server."
.venv/bin/python manage.py runserver "127.0.0.1:${SERVER_PORT}"
