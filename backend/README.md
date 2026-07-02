# Push Notification System — Backend

Production-grade multi-channel push notification service built with FastAPI,
PostgreSQL, Redis, Celery, and Firebase Cloud Messaging (FCM).

---

## Project Overview

This service is responsible for ingesting, persisting, scheduling, and
delivering push notifications at scale. It exposes a secure HTTP API
(JWT-authenticated) for device registration, user management, template
administration, and notification dispatching. Heavy and asynchronous work
(FAN-out delivery, retries, analytics) is off-loaded to Celery workers
backed by Redis.

### Key Capabilities

- JWT-based authentication (access + refresh tokens, role-based access).
- Device registration and lifecycle management for FCM tokens.
- Notification templating with variable interpolation and localization.
- Multi-channel dispatch (mobile push, web push via FCM) with per-channel
  routing.
- Reliable, retried delivery through Celery with exponential backoff and
  dead-letter handling.
- Idempotency keys to guarantee exactly-once delivery semantics.
- Horizontal scalability, structured logging, and operational readiness.

---

## Tech Stack

| Layer                | Technology                         |
| -------------------- | ---------------------------------- |
| Runtime              | Python 3.12                        |
| Web Framework        | FastAPI 0.115+                     |
| ASGI Server          | Uvicorn (standard)                 |
| Data Validation      | Pydantic v2, pydantic-settings     |
| ORM                  | SQLAlchemy 2.x (async)             |
| Migrations           | Alembic                            |
| Database             | PostgreSQL 16+                     |
| Cache / Broker       | Redis 7+                           |
| Task Queue           | Celery 5.4+                        |
| Push Provider        | Firebase Admin SDK (FCM)           |
| Auth                 | python-jose (JWT), passlib (bcrypt)|
| Observability        | structlog, Sentry, OpenTelemetry   |
| Testing              | pytest, pytest-asyncio, coverage   |
| Lint / Format        | Ruff, Black, isort, mypy           |
| Containerization     | Docker, Docker Compose             |
| License              | MIT                                |

---

## Folder Structure

```
backend/
├── pyproject.toml          # Project metadata + tool configuration
├── requirements.txt        # Pinned runtime dependencies
├── requirements-dev.txt    # Development-only dependencies
├── .env.example            # Environment variable template
├── .gitignore              # VCS ignore rules
├── .editorconfig           # Cross-editor style configuration
├── README.md               # This document
├── LICENSE                 # MIT license
├── Dockerfile              # Production container image
├── docker-compose.yml      # Local stack (api, worker, beat, postgres, redis)
├── alembic.ini             # Alembic configuration
├── app/                    # Application package (added in Module 2+)
│   ├── main.py
│   ├── core/               # Settings, security, logging, exceptions
│   ├── api/                # HTTP routes & dependencies
│   ├── models/             # SQLAlchemy ORM models
│   ├── schemas/            # Pydantic request/response models
│   ├── repositories/       # Data-access layer
│   ├── services/           # Business logic
│   ├── workers/            # Celery tasks & worker entry points
│   ├── integrations/       # External providers (FCM, APNs, web push)
│   ├── db/                 # Engine, session, base model
│   └── utils/              # Shared helpers
├── tests/                  # Test suite
│   ├── unit/
│   ├── integration/
│   └── conftest.py
├── alembic/                # Database migrations
│   ├── env.py
│   └── versions/
└── scripts/                # Operational scripts
    ├── bootstrap.sh
    └── seed.py
```

---

## Installation

### Prerequisites

- Python **3.12** or newer
- PostgreSQL **16+**
- Redis **7+**
- (Optional) Docker 24+ and Docker Compose v2 for the container workflow

### 1. Clone the repository

```bash
git clone https://github.com/your-org/push-notification-system.git
cd push-notification-system/backend
```

### 2. Create a virtual environment

```bash
python3.12 -m venv .venv
source .venv/bin/activate          # Linux / macOS
# .venv\Scripts\activate           # Windows (PowerShell)
```

### 3. Install dependencies

```bash
# Runtime + development
pip install --upgrade pip
pip install -r requirements-dev.txt

# Or, when using the project as a package
pip install -e ".[dev]"
```

### 4. Configure environment variables

```bash
cp .env.example .env
# Edit .env and populate DATABASE_URL, REDIS_URL, SECRET_KEY, FIREBASE_* ...
```

> Generate a strong secret key with: `openssl rand -hex 32`

### 5. Run database migrations

```bash
alembic upgrade head
```

### 6. (Optional) Seed initial data

```bash
python scripts/seed.py
```

---

## Local Development

### Start the API server

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Interactive documentation is available at:

- Swagger UI: <http://localhost:8000/docs>
- ReDoc:      <http://localhost:8000/redoc>
- OpenAPI:    <http://localhost:8000/openapi.json>

### Start a Celery worker

```bash
celery -A app.workers.celery_app worker --loglevel=INFO
```

### Start Celery beat (scheduled tasks)

```bash
celery -A app.workers.celery_app beat --loglevel=INFO
```

### Run the test suite

```bash
# All tests
pytest

# With coverage
pytest --cov=app --cov-report=term-missing
```

---

## Docker

The repository ships with a `Dockerfile` and `docker-compose.yml` that build
and orchestrate the full stack: API, Celery worker, Celery beat, PostgreSQL,
and Redis.

### Build images and start the stack

```bash
docker compose up --build
```

This will:

1. Build the application image using `python:3.12-slim`.
2. Start PostgreSQL and Redis services.
3. Run Alembic migrations on boot.
4. Launch the FastAPI server on `http://localhost:8000`.
5. Launch a Celery worker and beat scheduler.

### Tear down the stack

```bash
docker compose down               # Stop and remove containers
docker compose down -v            # Also remove named volumes
```

### Useful one-off commands

```bash
# Run tests inside the container
docker compose run --rm api pytest

# Open a shell in the API container
docker compose exec api bash

# Apply migrations manually
docker compose exec api alembic upgrade head
```

---

## Development Workflow

This project follows **Git Flow** with trunk-based feature branches and
required status checks on `main`.

1. **Branch.** Create a feature branch:
   `git checkout -b feature/<short-description>`.
2. **Implement.** Follow the standards in
   [`11_CODING_STANDARDS.md`](docs/11_CODING_STANDARDS.md).
3. **Test.** Add/adjust unit and integration tests. Maintain coverage ≥ 80%.
4. **Format & lint.** Run the toolchain before committing:
   ```bash
   black .
   isort .
   ruff check .
   ruff format .
   mypy app
   pytest
   ```
5. **Pre-commit hooks.** Install once: `pre-commit install`.
6. **Commit & push.** Use
   [Conventional Commits](https://www.conventionalcommits.org/) messages.
7. **Pull request.** Open a PR against `main`, link an issue, ensure CI is
   green, and request review from at least one maintainer.
8. **Deploy.** Merges to `main` trigger the CI/CD pipeline that builds,
   tests, scans, and deploys images to the target environment
   (see [`12_DEPLOYMENT_GUIDE.md`](docs/12_DEPLOYMENT_GUIDE.md)).

### Coding Standards (summary)

- **Python 3.12**, type hints everywhere (`mypy --strict`).
- Async-first code paths for all I/O.
- Repository → Service → API layering; no business logic in routes.
- Pydantic v2 models for every request, response, and internal DTO.
- Explicit configuration via `pydantic-settings`; **no hard-coded secrets**.
- Structured logging with `structlog` and request correlation IDs.
- Tests live under `tests/` mirroring the `app/` package layout.

---

## License

This project is released under the **MIT License**. See
[`LICENSE`](LICENSE) for the full text.

© 2026 Push Notification System Contributors.
