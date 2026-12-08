#!/bin/bash
set -Eeuo pipefail
cd "$(dirname "$0")"

# --staging is a complete first-run demo setup; production remains separate.
case "${1:-}" in
    '') SERVICES=(production staging) ;;
    --staging) SERVICES=(staging) ;;
    *) printf 'Usage: %s [--staging]\n' "$0" >&2; exit 1 ;;
esac
if [ "$#" -gt 1 ]; then printf 'Usage: %s [--staging]\n' "$0" >&2; exit 1; fi

# Keep redirected output readable; use ANSI accents only in capable terminals.
GREEN='' BOLD='' RED='' RESET='' UNDERLINE=''
if [ -t 1 ] && [ "${TERM:-dumb}" != dumb ] && [ -z "${NO_COLOR+x}" ]; then
    GREEN=$'\033[1;32m'
    BOLD=$'\033[1m'
    UNDERLINE=$'\033[4m'
    RED=$'\033[1;31m'
    RESET=$'\033[0m'
fi
# Print the text banner before the startup heading.
while IFS= read -r banner_line; do
    if [ -n "$RESET" ]; then
        printf '%b\n' "$banner_line"
    else
        printf '%s\n' "$banner_line" | sed 's/\\033\[[0-9;]*m//g'
    fi
done <<'TORO_BANNER'
\033[0;37m \033[0;32m▄▄▀▀▀████\033[0;92;42m░░▒▓\033[0;92m▄\033[0;37m    \033[0;32m▄█▀▀██\033[0;92;42m▒▓\033[0;92m▄▄\033[0;37m           \033[0;32m▄▄\033[0;92m▄▄▄\033[0;37m         \033[0;32m▄█▀▀██\033[0;92;42m▒▓\033[0;92m▄▄\033[0;37m    \033[0m
\033[0;32m▀\033[0;37m       \033[0;97m▄\033[0;37m \033[0;32m███\033[0;92;42m▒▓\033[0;92m▌\033[0;37m \033[0;32m▄▀\033[0;37m  \033[0;97m▄\033[0;37m   \033[0;32m▀\033[0;92;42m░▒▓▓\033[0;92m▄\033[0;37m     \033[0;32m▄▄███\033[0;92;42m░░▒▒▓▓\033[0;92m▄\033[0;37m    \033[0;32m▄▀\033[0;37m  \033[0;97m▄\033[0;37m   \033[0;32m▀\033[0;92;42m░▒▓▓\033[0;92m▄\033[0;37m  \033[0m
\033[0;37m       \033[0;97m▐\033[0;97;47m▒▓\033[0;37m \033[0;32m▀██\033[0;92;42m▒▓\033[0;37m  ▄\033[0;97;47m▒▓\033[0;37m      \033[0;32m█\033[0;92;42m▒▓▓\033[0;92m▄\033[0;37m  \033[0;32m▄▀▀\033[0;37m \033[0;97m▄\033[0;37m   \033[0;32m▀\033[0;32;42m \033[0;92;42m░▒▓▓\033[0;92m▌\033[0;37m    ▄\033[0;97;47m▒▓\033[0;37m      \033[0;32m█\033[0;92;42m▒▓▓\033[0;92m▄\033[0;37m \033[0m
\033[0;37m       ▐\033[0;97;47m░░\033[0;37m   \033[0;92;42m░ \033[0;37m  ▐\033[0;97;47m░░\033[0;37m▌      \033[0;32m▐\033[0;92;42m░░▒▓\033[0;37m   \033[0;32m▀\033[0;37m \033[0;97m▐\033[0;97;47m▓▓\033[0;37m   \033[0;32m▐█\033[0;92;42m░▒▓\033[0;37m    ▐\033[0;97;47m░░\033[0;37m▌      \033[0;32m▐\033[0;92;42m░░▒▓\033[0;37m \033[0m
\033[0;37m       ▐\033[0;90;47m░░\033[0;37m  \033[0;32m▀\033[0;37m    ▐\033[0;90;47m░░\033[0;37m        \033[0;32m██\033[0;92;42m░▒\033[0;92m▌\033[0;37m    ▐\033[0;97;47m▒\033[0;90;47m░\033[0;37m  \033[0;32m▄█\033[0;92;42m░▒\033[0;32m▀\033[0;37m     ▐\033[0;90;47m░░\033[0;37m        \033[0;32m██\033[0;92;42m░▒\033[0;92m▌\033[0m
\033[0;37m        \033[0;90;47m▒\033[0;37m▌        \033[0;90;47m▒\033[0;37m▌        \033[0;32m███\033[0;92;42m░\033[0;32m▌\033[0;37m     \033[0;90;47m░\033[0;37m▌\033[0;32m▄▀▀▀▄▄\033[0;92m▄\033[0;32m▄\033[0;37m     \033[0;90;47m▒\033[0;37m▌        \033[0;32m███\033[0;92;42m░\033[0;32m▌\033[0m
\033[0;37m        \033[0;90;47m▓\033[0;37m▌        \033[0;90m▐\033[0;90;47m▓\033[0;37m▌      \033[0;32m▐██\033[0;92;42m░\033[0;32m█▌\033[0;37m     \033[0;90;47m▓\033[0;37m▌   \033[0;32m▀▀█\033[0;92;42m░▒▓\033[0;92m▄\033[0;37m   \033[0;90m▐\033[0;90;47m▓\033[0;37m▌      \033[0;32m▐██\033[0;92;42m░\033[0;32m█▌\033[0m
\033[0;37m        \033[0;90m█\033[0;37m          \033[0;90m▐█\033[0;37m      \033[0;32m██\033[0;92;42m░\033[0;32m██\033[0;37m      \033[0;90m█\033[0;37m      \033[0;32m▐█\033[0;92;42m░▒▓\033[0;92m▌\033[0;37m   \033[0;90m▐█\033[0;37m      \033[0;32m██\033[0;92;42m░\033[0;32m██\033[0;37m \033[0m
\033[0;37m        \033[0;90m▐\033[0;37m         \033[0;32m▄\033[0;37m \033[0;90m▀▀▄\033[0;37m  \033[0;32m▄████\033[0;32;42m \033[0;37m       \033[0;90m▓\033[0;37m      \033[0;32m▐█\033[0;92;42m░▒▓\033[0;92m▌\033[0;37m  \033[0;32m▄\033[0;37m \033[0;90m▀▀▄\033[0;37m  \033[0;32m▄████\033[0;32;42m \033[0;37m  \033[0m
\033[0;37m                   \033[0;32m▀█▄▄▄████▀▀\033[0;37m        \033[0;90m▐\033[0;37m      \033[0;32m█\033[0;92;42m░▒▓░\033[0;37m    \033[0;32m▀█▄▄▄████▀▀\033[0;37m   \033[0m
\033[0;37m                     \033[0;32m▀▀▀▀▀\033[0;37m                    \033[0;32m▀▀▀\033[0;37m       \033[0;32m▀▀▀▀▀\033[0;37m       \033[0m
TORO_BANNER
unset banner_line
printf '\n%sBuilt by @Slanberg%s\nLocal environments\n\n' "$BOLD" "$RESET"

STEP_TIMEOUT=${STEP_TIMEOUT:-300}
case "$STEP_TIMEOUT" in
    ''|*[!0-9]*|0) printf 'STEP_TIMEOUT must be a positive number of seconds.\n' >&2; exit 1 ;;
esac
LOG_DIR=$(mktemp -d "${TMPDIR:-/tmp}/local-boot.XXXXXX")
LAUNCH_LOG="$LOG_DIR/setup.log"
: > "$LAUNCH_LOG"
TASK_PID=''
COMPOSE=()
# Track descendants without enabling Bash job control in the terminal.
collect_children() {
    local child
    for child in $(pgrep -P "$1" 2>/dev/null || true); do
        collect_children "$child"
        TASK_CHILDREN+=("$child")
    done
}
stop_task() {
    [ -n "$TASK_PID" ] || return 0
    TASK_CHILDREN=()
    collect_children "$TASK_PID"
    if [ "${#TASK_CHILDREN[@]}" -gt 0 ]; then
        kill -TERM "${TASK_CHILDREN[@]}" 2>/dev/null || true
    fi
    kill -TERM "$TASK_PID" 2>/dev/null || true
    if [ "${#TASK_CHILDREN[@]}" -gt 0 ]; then
        sleep 1
        kill -KILL "${TASK_CHILDREN[@]}" 2>/dev/null || true
    fi
    kill -KILL "$TASK_PID" 2>/dev/null || true
    wait "$TASK_PID" 2>/dev/null || true
    TASK_PID=''
}
trap stop_task EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
management_help() {
    printf '\nRun these commands from: %s\n' "$PWD"
    printf 'Status      %s ps\nFollow      %s logs -f\n' "${COMPOSE[*]}" "${COMPOSE[*]}"
    printf 'Stop        %s stop\n' "${COMPOSE[*]}"
    printf 'Remove      %s down --remove-orphans (preserves database volumes)\n' "${COMPOSE[*]}"
    printf 'Start again ./start_server.command'
    if [ "${#SERVICES[@]}" -eq 1 ]; then printf ' --staging'; fi
    printf '\nRebuild     Stop and remove containers, then run Start again.\n'
}

on_error() {
    trap - ERR
    printf '\n%sStartup failed%s\n\n' "$RED" "$RESET"
    cat "$LAUNCH_LOG"
    if [ "${#COMPOSE[@]}" -gt 0 ]; then
        management_help
        printf '\nCheck port owners: docker ps --format "table {{.ID}}\t{{.Names}}\t{{.Ports}}"\n'
        printf 'If another container owns the port, inspect it before using docker stop <container-id>.\n'
        printf 'Or set unused PRODUCTION_PORT and STAGING_PORT values in .env.\n'
    fi
    printf '\nLogs        %s\n' "$LOG_DIR"
    if [ -t 0 ] && [ -t 1 ]; then read -r -p 'Press Enter to close. ' || true; fi
    exit 1
}
trap on_error ERR

run_step() {
    local stage="$1" title="$2" tick=0 elapsed result=0 started=$SECONDS
    local frames=('⠋' '⠙' '⠹' '⠸' '⠼' '⠴' '⠦' '⠧' '⠇' '⠏')
    shift 2
    LAUNCH_LOG="$LOG_DIR/$(printf '%02d' "$stage").log"
    (trap - ERR EXIT INT TERM; "$@") > "$LAUNCH_LOG" 2>&1 &
    TASK_PID=$!
    if [ ! -t 1 ] || [ "${TERM:-dumb}" = dumb ]; then
        printf '·  %02d/%02d  %-22s  Running\n' "$stage" "${#STEPS[@]}" "$title"
    fi
    while kill -0 "$TASK_PID" 2>/dev/null; do
        elapsed=$((SECONDS - started))
        if [ "$elapsed" -ge "$STEP_TIMEOUT" ]; then
            printf 'Stage timed out after %s seconds.\n' "$STEP_TIMEOUT" >> "$LAUNCH_LOG"
            stop_task
            result=124
            break
        fi
        if [ -t 1 ] && [ "${TERM:-dumb}" != dumb ]; then
            printf '\r\033[2K%s%s%s  %02d/%02d  %-22s  %4ss' "" "${frames[tick % 10]}" "$RESET" "$stage" "${#STEPS[@]}" "$title" "$elapsed"
        fi
        tick=$((tick + 1))
        sleep 0.1
    done
    if [ -n "$TASK_PID" ]; then
        wait "$TASK_PID" || result=$?
        TASK_PID=''
    fi
    elapsed=$((SECONDS - started))
    if [ -t 1 ] && [ "${TERM:-dumb}" != dumb ]; then printf '\r\033[2K'; fi
    if [ "$result" -ne 0 ]; then
        printf '%s✗%s  %02d/%02d  %-22s  %4ss  Failed\n' "$RED" "$RESET" "$stage" "${#STEPS[@]}" "$title" "$elapsed"
        return "$result"
    fi
    printf '%s✓%s  %02d/%02d  %-22s  %4ss\n' "$GREEN" "$RESET" "$stage" "${#STEPS[@]}" "$title" "$elapsed"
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
    # The stage runner owns the timeout, including runtime startup time.
    until docker info >/dev/null 2>&1; do sleep 1; done
}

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
    for key in POSTGRES_PASSWORD STAGING_POSTGRES_PASSWORD POSTGRES_ADMIN_PASSWORD STAGING_POSTGRES_ADMIN_PASSWORD; do
        if ! grep -q "^${key}=." .env; then
            local database_secret
            database_secret=$(openssl rand -hex 32) || return
            printf '\n%s=%s\n' "$key" "$database_secret" >> .env
        fi
    done
    "${COMPOSE[@]}" config --quiet
}

build_images() { "${COMPOSE[@]}" build "${SERVICES[@]}"; }
initialize_staging() { "${COMPOSE[@]}" run --rm staging python manage.py setup_staging; }
launch_apps() { "${COMPOSE[@]}" up -d --remove-orphans --wait --wait-timeout "$STEP_TIMEOUT" "${SERVICES[@]}"; }

already_running() {
    local service id state
    for service in "${SERVICES[@]}"; do
        # An internal healthcheck can pass even after Docker loses networking.
        # Require an active published port before taking the already-running path.
        local address
        address=$("${COMPOSE[@]}" port "$service" 8000 2>/dev/null) || return 1
        [ -n "$address" ] || return 1
        for service in "$service" "${service}_db"; do
            id=$("${COMPOSE[@]}" ps -q "$service") || return 1
            [ -n "$id" ] || return 1
            state=$(docker inspect --format '{{.State.Status}}:{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$id") || return 1
            [ "$state" = running:healthy ] || return 1
        done
    done
}

# Add or reorder stages here; numbering and the total are automatic.
STEPS=(wait_for_engine prepare_config build_images initialize_staging launch_apps)
TITLES=('Docker engine' 'Configuration' 'Build images' 'Prepare staging demo' 'Start applications')
for ((i = 0; i < ${#STEPS[@]}; i++)); do
    run_step "$((i + 1))" "${TITLES[i]}" "${STEPS[i]}"
    if [ "$i" -eq 1 ] && already_running; then
        printf '\nAlready running; skipping build, demo setup, and recreation.\n'
        break
    fi
done

printf '\n%sReady%s\n\n' "$BOLD" "$RESET"
for service in "${SERVICES[@]}"; do
    "${COMPOSE[@]}" port "$service" 8000 | while IFS= read -r address; do
        # Compose may report wildcard bindings; browsers need a usable host.
        case "$address" in
            0.0.0.0:*) address="127.0.0.1:${address##*:}" ;;
            '[::]:'*|':::'*) address="[::1]:${address##*:}" ;;
        esac
        case "$service" in production) label=Production ;; staging) label=Staging ;; esac
        url="http://$address/admin/"
        printf '%-10s  ' "$label"
        if [ -t 1 ] && [ "${TERM:-dumb}" != dumb ]; then
            # OSC 8 links open in the browser in terminals that support them.
            printf '\033]8;;%s\033\\%s%s%s%s\033]8;;\033\\\n' "$url" "$GREEN" "$UNDERLINE" "$url" "$RESET"
        else
            printf '%s\n' "$url"
        fi
    done
done
printf '\nLogs        %s\n' "$LOG_DIR"
management_help
printf 'Admin       %s exec production python manage.py createsuperuser\n' "${COMPOSE[*]}"
printf 'Staging     %s exec staging python manage.py changepassword admin@example.com\n' "${COMPOSE[*]}"
printf '\nApplications keep running after this window closes.\n'
if [ -t 0 ] && [ -t 1 ]; then read -r -p 'Press Enter to close. ' || true; fi
