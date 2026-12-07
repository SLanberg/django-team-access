#!/bin/bash
set -Eeuo pipefail
cd "$(dirname "$0")"

# Keep redirected output readable; use ANSI accents only in capable terminals.
GREEN='' DIM='' RED='' RESET=''
if [ -t 1 ] && [ "${TERM:-dumb}" != dumb ] && [ -z "${NO_COLOR+x}" ]; then
    GREEN=$'\033[1;32m'
    DIM=$'\033[2m'
    RED=$'\033[1;31m'
    RESET=$'\033[0m'
fi
printf '\n%s' "$GREEN"
cat <<'CONSOLE'
    +------------------------------------------------------+
    |  L O C A L  / /  B O O T                             |
    |  container control console                           |
    +------------------------------------------------------+
CONSOLE
printf '%s\n' "$RESET"

LAUNCH_LOG=$(mktemp "${TMPDIR:-/tmp}/local-boot.XXXXXX")
TASK_PID=''
cleanup() {
    if [ -n "$TASK_PID" ]; then
        kill "$TASK_PID" 2>/dev/null || true
        wait "$TASK_PID" 2>/dev/null || true
    fi
    rm -f "$LAUNCH_LOG"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
on_error() {
    trap - ERR
    printf '\n  %s[ HALT ]%s  Boot sequence interrupted.\n\n' "$RED" "$RESET"
    cat "$LAUNCH_LOG"
    printf '\n  %s[ NEXT ]%s  Resolve the error above, then run again.\n' "$GREEN" "$RESET"
    printf '  %s[ DATA ]%s  Existing data has been preserved.\n\n' "$DIM" "$RESET"
    if [ -t 0 ]; then read -r -p '[ ENTER ] Close console > ' || true; fi
    exit 1
}
trap on_error ERR

# Each stage keeps its own output so a failure can show the real diagnostic.
run_step() {
    local stage="$1" title="$2" tick=0 frame
    shift 2
    : > "$LAUNCH_LOG"
    (trap - ERR EXIT; "$@") > "$LAUNCH_LOG" 2>&1 &
    TASK_PID=$!
    if [ -t 1 ] && [ "${TERM:-dumb}" != dumb ]; then
        while kill -0 "$TASK_PID" 2>/dev/null; do
            case $((tick % 4)) in 0) frame='>   ' ;; 1) frame='>>  ' ;; 2) frame='>>> ' ;; 3) frame=' >>>' ;; esac
            printf '\r\033[2K  %s[ %s ]%s  %02d/05  %s' "$GREEN" "$frame" "$RESET" "$stage" "$title"
            tick=$((tick + 1))
            sleep 0.15
        done
    else
        printf '  [ RUN  ]  %02d/05  %s\n' "$stage" "$title"
    fi
    local result=0
    wait "$TASK_PID" || result=$?
    TASK_PID=''
    if [ -t 1 ] && [ "${TERM:-dumb}" != dumb ]; then printf '\r\033[2K'; fi
    if [ "$result" -ne 0 ]; then
        printf '  %s[ FAIL ]%s  %02d/05  %s\n' "$RED" "$RESET" "$stage" "$title"
        return "$result"
    fi
    printf '  %s[  OK  ]%s  %02d/05  %s\n' "$GREEN" "$RESET" "$stage" "$title"
}

command -v docker >/dev/null || { printf 'Install Docker Desktop or Docker Engine first.\n' > "$LAUNCH_LOG"; false; }
if docker compose version >/dev/null 2>&1; then
    COMPOSE=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
    COMPOSE=(docker-compose)
else
    printf 'Docker Compose is required. Install Docker Desktop or Compose v2.\n' > "$LAUNCH_LOG"
    false
fi

wait_for_engine() {
    if docker info >/dev/null 2>&1; then return; fi
    if [ "$(uname -s)" = Darwin ] && command -v colima >/dev/null 2>&1; then
        colima start || return $?
        docker context use colima || return $?
    elif [ "$(uname -s)" = Darwin ] && [ -d /Applications/Docker.app ]; then
        open -a Docker || return $?
    else
        printf 'Start your Docker engine, then launch this script again.\n'
        return 1
    fi
    local attempt
    for attempt in {1..120}; do
        if docker info >/dev/null 2>&1; then return; fi
        sleep 1
    done
    printf 'Docker did not become ready within 120 seconds. Check your Docker runtime and context.\n'
    return 1
}
run_step 1 'Connect :: Docker engine' wait_for_engine

prepare_config() {
    if [ ! -f .env ]; then
        command -v openssl >/dev/null || { printf 'OpenSSL is required to generate the initial secret.\n'; return 1; }
        local secret
        secret=$(openssl rand -hex 50) || return
        (umask 077; sed "s/^DJANGO_SECRET_KEY=$/DJANGO_SECRET_KEY=$secret/" .env.example > .env)
    fi
    # Upgrade existing configuration without replacing the production secret.
    if ! grep -q '^STAGING_SECRET_KEY=.' .env; then
        local staging_secret
        staging_secret=$(openssl rand -hex 50) || return
        printf '\nSTAGING_SECRET_KEY=%s\n' "$staging_secret" >> .env
    fi
    "${COMPOSE[@]}" config --quiet
}
run_step 2 'Load    :: runtime configuration' prepare_config
run_step 3 'Build   :: application images' "${COMPOSE[@]}" build production staging

# Initialize fresh databases only. Existing databases require reviewed migrations,
# including the documented team-permission cutover preflight when applicable.
verify_databases() {
    local service
    for service in production staging; do
        printf 'Checking %s database.\n' "$service"
        "${COMPOSE[@]}" run --rm --no-deps -T "$service" python -c '
from pathlib import Path
import os, django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()
from django.conf import settings
from django.core.management import call_command
path = Path(settings.DATABASES["default"]["NAME"])
if path.exists() and path.stat().st_size:
    print("Existing database: checking for unapplied migrations.")
    print("If pending, review README migration instructions and apply them explicitly.")
    call_command("migrate", check_unapplied=True)
else:
    call_command("migrate", interactive=False)
' || return $?
    done
}
run_step 4 'Verify  :: database migrations' verify_databases
run_step 5 'Launch  :: applications / health checks' "${COMPOSE[@]}" up -d --remove-orphans --wait --wait-timeout 90 production staging

printf '\n  %s[ LIVE ]%s  Application online.\n' "$GREEN" "$RESET"
for service in production staging; do
    "${COMPOSE[@]}" port "$service" 8000 | while IFS= read -r address; do
        printf '  %s > http://%s/admin/\n' "$service" "$address"
    done
done
printf '\n  Logs  > %s logs -f\n  Stop  > %s stop\n' "${COMPOSE[*]}" "${COMPOSE[*]}"
printf '  Admin > %s exec production python manage.py createsuperuser\n' "${COMPOSE[*]}"
printf '  Staging login > admin@example.com / admin (initial seed credentials)\n'
printf '\nThe app keeps running after this window closes.\n'
if [ -t 0 ]; then read -r -p '[ ENTER ] Close console > ' || true; fi
