#!/usr/bin/env bash
# =============================================================================
# wait-for-redis.sh - Block until Redis answers PING.
# =============================================================================
set -Eeuo pipefail

HOST="${REDIS_HOST:-redis}"
PORT="${REDIS_PORT:-6379}"
PASSWORD="${REDIS_PASSWORD:-}"
TIMEOUT="${REDIS_WAIT_TIMEOUT:-60}"
INTERVAL="${REDIS_WAIT_INTERVAL:-2}"

log() { printf '[wait-for-redis] %s\n' "$*"; }
die() { printf '[wait-for-redis] ERROR: %s\n' "$*" >&2; exit 1; }

trap 'die "interrupted"' INT TERM

start_ts=$(date +%s)
log "Waiting for Redis at ${HOST}:${PORT} (timeout=${TIMEOUT}s)"

while :; do
    if (echo > "/dev/tcp/${HOST}/${PORT}") >/dev/null 2>&1; then
        if command -v redis-cli >/dev/null 2>&1; then
            args=(--host "${HOST}" --port "${PORT}" --no-auth-warning PING)
            if [[ -n "${PASSWORD}" ]]; then
                args=(-a "${PASSWORD}" "${args[@]}")
            fi
            if redis-cli "${args[@]}" 2>/dev/null | grep -q '^PONG$'; then
                log "Redis is ready."
                exit 0
            fi
        else
            log "TCP port open, redis-cli unavailable, assuming ready."
            exit 0
        fi
    fi

    now=$(date +%s)
    if (( now - start_ts >= TIMEOUT )); then
        die "Redis did not become ready within ${TIMEOUT}s"
    fi
    sleep "${INTERVAL}"
done
