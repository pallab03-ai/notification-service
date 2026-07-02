#!/usr/bin/env bash
# =============================================================================
# start.sh - Container entrypoint
#  - Waits for PostgreSQL and Redis to become ready
#  - Applies Alembic migrations (idempotent)
#  - Starts the requested service (api | worker | beat)
# =============================================================================
set -Eeuo pipefail

SCRIPTS_DIR="/usr/local/bin/scripts"
APP_DIR="${APP_HOME:-/app}"

log()  { printf '[start.sh] %s\n' "$*"; }
die()  { printf '[start.sh] ERROR: %s\n' "$*" >&2; exit 1; }

trap 'die "interrupted"' INT TERM

# --- Configuration -----------------------------------------------------------
SERVICE_ROLE="${SERVICE_ROLE:-api}"
RUN_MIGRATIONS="${RUN_MIGRATIONS:-true}"
APP_HOST="${APP_HOST:-0.0.0.0}"
APP_PORT="${APP_PORT:-8000}"
APP_WORKERS="${APP_WORKERS:-1}"

cd "${APP_DIR}"

# --- Wait for dependencies ---------------------------------------------------
"${SCRIPTS_DIR}/wait-for-db.sh"
"${SCRIPTS_DIR}/wait-for-redis.sh"

# --- Database migrations -----------------------------------------------------
if [[ "${RUN_MIGRATIONS}" == "true" ]]; then
    log "Applying database migrations (alembic upgrade head)"
    if ! alembic upgrade head; then
        die "Alembic migration failed"
    fi
else
    log "Skipping migrations (RUN_MIGRATIONS=${RUN_MIGRATIONS})"
fi

# --- Launch service ----------------------------------------------------------
case "${SERVICE_ROLE}" in
    api)
        log "Starting Uvicorn on ${APP_HOST}:${APP_PORT} (workers=${APP_WORKERS})"
        exec uvicorn app.main:app \
            --host "${APP_HOST}" \
            --port "${APP_PORT}" \
            --workers "${APP_WORKERS}" \
            --proxy-headers \
            --forwarded-allow-ips='*' \
            --access-log \
            --no-server-header
        ;;
    worker)
        log "Starting Celery worker"
        exec celery -A app.workers.celery_app worker \
            --loglevel="${CELERY_LOG_LEVEL:-INFO}" \
            --concurrency="${CELERY_CONCURRENCY:-4}" \
            --max-tasks-per-child="${CELERY_MAX_TASKS_PER_CHILD:-1000}"
        ;;
    beat)
        log "Starting Celery beat"
        exec celery -A app.workers.celery_app beat \
            --loglevel="${CELERY_LOG_LEVEL:-INFO}"
        ;;
    *)
        die "Unknown SERVICE_ROLE='${SERVICE_ROLE}' (expected: api | worker | beat)"
        ;;
esac
