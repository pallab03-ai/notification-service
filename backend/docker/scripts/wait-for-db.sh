#!/usr/bin/env bash
# =============================================================================
# wait-for-db.sh - Block until PostgreSQL accepts connections.
# =============================================================================
set -Eeuo pipefail

HOST="${POSTGRES_HOST:-postgres}"
PORT="${POSTGRES_PORT:-5432}"
USER="${POSTGRES_USER:-postgres}"
DB="${POSTGRES_DB:-push_notifications}"
TIMEOUT="${POSTGRES_WAIT_TIMEOUT:-60}"
INTERVAL="${POSTGRES_WAIT_INTERVAL:-2}"

log() { printf '[wait-for-db] %s\n' "$*"; }
die() { printf '[wait-for-db] ERROR: %s\n' "$*" >&2; exit 1; }

trap 'die "interrupted"' INT TERM

start_ts=$(date +%s)
log "Waiting for PostgreSQL at ${HOST}:${PORT} (db=${DB}, user=${USER}, timeout=${TIMEOUT}s)"

while :; do
    if (echo > "/dev/tcp/${HOST}/${PORT}") >/dev/null 2>&1; then
        if command -v psql >/dev/null 2>&1; then
            if PGPASSWORD="${POSTGRES_PASSWORD:-}" psql \
                    --host="${HOST}" \
                    --port="${PORT}" \
                    --username="${USER}" \
                    --dbname="${DB}" \
                    --command='SELECT 1' \
                    --no-psqlrc --quiet >/dev/null 2>&1; then
                log "PostgreSQL is ready."
                exit 0
            fi
        else
            log "TCP port open, psql unavailable, assuming ready."
            exit 0
        fi
    fi

    now=$(date +%s)
    if (( now - start_ts >= TIMEOUT )); then
        die "PostgreSQL did not become ready within ${TIMEOUT}s"
    fi
    sleep "${INTERVAL}"
done
