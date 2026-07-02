# syntax=docker/dockerfile:1.7
# =============================================================================
# Push Notification System - Backend Dockerfile
# Multi-stage build: builder -> runtime
# Used by both the FastAPI API and the Celery worker (target selector).
# =============================================================================

# -----------------------------------------------------------------------------
# Stage 1: builder
# Build a complete wheel set for runtime dependencies inside an isolated image
# so the final image does not need build toolchains.
# -----------------------------------------------------------------------------
FROM python:3.12-slim-bookworm AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore

WORKDIR /build

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential \
        gcc \
        libpq-dev \
        libffi-dev \
        libssl-dev \
        curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --prefix=/install --no-cache-dir -r requirements.txt


# -----------------------------------------------------------------------------
# Stage 2: runtime
# Minimal final image with only the libraries required at runtime.
# -----------------------------------------------------------------------------
FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONFAULTHANDLER=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore \
    APP_HOME=/app \
    APP_USER=appuser \
    APP_UID=1000 \
    APP_GID=1000 \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    LANGUAGE=C.UTF-8 \
    TZ=UTC

# OS-level runtime libraries and tools
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libpq5 \
        tini \
        tzdata \
        curl \
        ca-certificates \
        gnupg \
    && ln -snf /usr/share/zoneinfo/$TZ /etc/localtime \
    && echo $TZ > /etc/timezone \
    && dpkg-reconfigure --frontend noninteractive tzdata \
    && rm -rf /var/lib/apt/lists/*

# Bring in the prebuilt Python packages
COPY --from=builder /install /usr/local

# Create non-root user and application directory
RUN groupadd --system --gid $APP_GID $APP_USER \
    && useradd --system --uid $APP_UID --gid $APP_GID \
       --home-dir $APP_HOME --shell /usr/sbin/nologin \
       --no-create-home $APP_USER \
    && mkdir -p $APP_HOME \
    && chown -R $APP_UID:$APP_GID $APP_HOME

WORKDIR $APP_HOME

# Copy application code
COPY --chown=$APP_UID:$APP_GID . $APP_HOME

# Copy and prepare helper scripts with proper permissions
COPY --chown=$APP_UID:$APP_GID docker/scripts/ /usr/local/bin/scripts/
RUN chmod -R a+rx /usr/local/bin/scripts

USER $APP_UID:$APP_GID

EXPOSE 8000

# Healthcheck for the API process
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/health/live || exit 1

# tini provides proper signal forwarding and zombie reaping for PID 1
ENTRYPOINT ["/usr/bin/tini", "--"]

# Default command runs migrations then starts the API.
# The worker target overrides CMD via docker-compose.
CMD ["sh", "/usr/local/bin/scripts/start.sh"]
