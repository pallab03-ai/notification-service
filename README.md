# Push Notification System

A full-stack push notification platform — FastAPI backend with Firebase Cloud Messaging (FCM) delivery and a Jetpack Compose Android client. Notifications are queued via Redis/Celery and delivered through Firebase to Android devices in real time.

```
┌──────────┐     HTTP/REST      ┌──────────────┐     Redis      ┌──────────────┐     FCM      ┌──────────┐
│  Android │ ──────────────────▶│  FastAPI      │───────────────▶│   Celery     │────────────▶│ Firebase │
│   App    │◀──────────────────│  (uvicorn)    │                │   Worker     │             │   (FCM)  │
└──────────┘                    └──────┬───────┘                └──────────────┘             └────┬─────┘
                                      │                                                          │
                                      │                    ┌──────────────────────────────────────┘
                                      ▼                    ▼
                               ┌──────────┐         ┌──────────┐
                               │PostgreSQL│         │  Android │
                               │   17     │         │  Device  │
                               └──────────┘         └──────────┘
```

---

## Key Features

| Feature | iOS (APNs) | Android (FCM) | Status |
|---------|-----------|---------------|--------|
| **Permission Handling** | `requestAuthorization` for alert/sound/badge | Runtime `POST_NOTIFICATIONS` permission prompt | Implemented |
| **Token Registration** | APNs device token → server | FCM token → `POST /api/v1/devices` | Implemented |
| **Payload Management** | JSON alert title/body/data | Notification + `data_payload` (JSONB) | Implemented |
| **Foreground & Background** | `willPresent` / `didReceive` | `onMessageReceived` + system notification | Implemented |
| **Background Modes** | Silent push / `content-available` | Data-only message (no `notification` field) | Implemented |

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Backend API | FastAPI 0.115 + Uvicorn |
| Worker | Celery 5.4 + Redis |
| Database | PostgreSQL 17 + SQLAlchemy 2.0 (async) |
| Push Provider | Firebase Admin SDK |
| Auth | JWT (HS256) + bcrypt |
| Android | Kotlin, Jetpack Compose, Retrofit, Firebase Messaging |
| Containerization | Docker + Docker Compose |

---

## Prerequisites

- **Python 3.12+**
- **PostgreSQL 17** (or the one in Docker)
- **Redis 7** (or the one in Docker)
- **Firebase project** with a service account JSON
- **Android Studio** (for the client app)
- **Docker Desktop** (optional, for containerized deployment)

---

## Quick Start (Local)

```powershell
# 1. Clone and enter the backend
cd push_notification/backend

# 2. Create a .env file (copy from example)
cp .env.example .env

# 3. Edit .env with your values:
#    DATABASE_ASYNC_URL=postgresql+asyncpg://postgres:YOUR_PASS@localhost:5432/push_notifications
#    DATABASE_SYNC_URL=postgresql+psycopg2://postgres:YOUR_PASS@localhost:5432/push_notifications
#    AUTH_SECRET_KEY=your-secret-at-least-32-chars
#    FIREBASE_CREDENTIALS=secret/your-firebase-key.json

# 4. Install dependencies
pip install -r requirements.txt

# 5. Run database migrations
alembic upgrade head

# 6. Start everything (API + worker + test push)
py -3.12 start.py

# Or start only services:
py -3.12 start.py --no-push

# Or API only (no worker):
py -3.12 start.py --api-only
```

Open `http://localhost:8001/docs` for the interactive API docs.

---

## Quick Start (Docker)

```powershell
cd push_notification/backend

# Edit .env.docker with your Firebase credentials path
# Then:
docker compose up --build
```

Services: `backend` (API on :8000), `worker` (Celery), `postgres` (:5432), `redis` (:6379).

---

## Project Structure

```
push_notification/
├── backend/                        FastAPI backend
│   ├── app/
│   │   ├── main.py                 FastAPI entrypoint
│   │   ├── api/v1/                 REST endpoints (auth, devices, notifications, delivery-logs, health)
│   │   ├── core/                   Auth, JWT, password hashing, Redis config
│   │   ├── database/               SQLAlchemy engine, session, Base, mixins
│   │   ├── models/                 ORM models (User, Device, Notification, DeliveryLog)
│   │   ├── schemas/                Pydantic DTOs + APIResponse envelope
│   │   ├── repositories/           Data-access layer
│   │   ├── services/               Business logic + FastAPI dependencies
│   │   ├── workers/                Celery app, delivery engine, retry policy, scheduler
│   │   ├── integrations/           Firebase Admin SDK client, config, health check
│   │   └── middleware/             Request logging, global exception handlers
│   ├── tests/                      2160+ pytest tests (unit + integration)
│   ├── alembic/                    Database migrations
│   ├── docker/                     Docker scripts + configs (Postgres init, Redis conf)
│   ├── Dockerfile                  Multi-stage build
│   ├── docker-compose.yml          Full stack orchestration
│   ├── start.py                    One-command local launcher
│   ├── requirements.txt            Pinned dependencies
│   └── .env.example                Environment template
│
├── PushNotificationAndroid/        Android client
│   ├── app/
│   │   ├── src/main/java/com/pallab/pushnotification/
│   │   │   ├── MainActivity.kt
│   │   │   ├── api/                Retrofit service interfaces
│   │   │   ├── auth/               Login, register, token management
│   │   │   ├── firebase/           FCM token registration + PushMessagingService
│   │   │   ├── model/              Data classes
│   │   │   ├── ui/                 Jetpack Compose screens
│   │   │   └── utils/              Helpers (token storage, network)
│   │   ├── google-services.json    Firebase project config
│   │   └── build.gradle.kts
│   └── gradle/                     Gradle wrapper + version catalog
│
├── docs/                           Architecture, API specs, database design, deployment guides
└── reports/                        Module-by-module progression reports
```

---

## API Endpoints

All endpoints prefixed with `/api/v1`. Full OpenAPI spec at `/docs`.

### Auth
| Method | Path | Description |
|--------|------|-------------|
| POST | `/auth/register` | Create account |
| POST | `/auth/login` | Get JWT tokens |
| POST | `/auth/refresh` | Refresh access token |
| POST | `/auth/logout` | Invalidate session |
| POST | `/auth/change-password` | Update password |
| GET | `/auth/me` | Current user profile |

### Devices
| Method | Path | Description |
|--------|------|-------------|
| POST | `/devices` | Register FCM device |
| GET | `/devices` | List my devices |
| GET | `/devices/{id}` | Get device details |
| PUT | `/devices/{id}` | Update device metadata |
| PATCH | `/devices/{id}/token` | Rotate FCM token |
| PATCH | `/devices/{id}/activate` | Activate device |
| PATCH | `/devices/{id}/deactivate` | Deactivate device |
| DELETE | `/devices/{id}` | Soft-delete device |

### Notifications
| Method | Path | Description |
|--------|------|-------------|
| POST | `/notifications` | Create + queue notification |
| GET | `/notifications` | List my notifications |
| GET | `/notifications/{id}` | Get notification details |
| PUT | `/notifications/{id}` | Update notification |
| PATCH | `/notifications/{id}/cancel` | Cancel scheduled notification |
| DELETE | `/notifications/{id}` | Soft-delete notification |

### Delivery Logs
| Method | Path | Description |
|--------|------|-------------|
| GET | `/delivery-logs` | List delivery records |
| GET | `/delivery-logs/{id}` | Get delivery details |
| GET | `/notifications/{id}/delivery-logs` | Logs for a notification |
| GET | `/devices/{id}/delivery-logs` | Logs for a device |

### Health
| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Full health (DB + Firebase) |
| GET | `/health/live` | Liveness probe |
| GET | `/health/ready` | Readiness probe |

---

## Android App Setup

1. Open `PushNotificationAndroid/` in Android Studio
2. Sync Gradle — it auto-downloads dependencies
3. Place your `google-services.json` in `app/`
4. Update `BASE_URL` in the app to point to your backend:
   ```kotlin
   // For local dev (phone on same network):
   const val BASE_URL = "http://192.168.x.x:8001/api/v1/"
   ```
5. Build & run on a physical device (FCM requires Google Play Services)

### Key Android Features
- **Auto-registration**: FCM token is registered with the backend on every login
- **Token reassignment**: When a new user logs in, the device token is reassigned to them
- **Push messaging service**: Receives FCM messages in the background
- **Notification history**: View past notifications in-app
- **JWT authentication**: Secure token storage with automatic refresh

---

## How Notifications Flow

1. Client calls `POST /notifications` with title, body, priority
2. Backend creates the notification (status: `queued`) and enqueues a Celery task to Redis
3. Celery worker picks up the task, initializes Firebase SDK
4. Worker loads the user's active Android devices
5. FCM messages are built and sent via Firebase Admin SDK
6. Firebase delivers to the Android device via FCM
7. Device receives the push (lock screen when app is in background, in-app handling when foreground)
8. Delivery log records the result (sent/failed/invalid_token)

---

## Testing

```powershell
cd push_notification/backend

# All tests (2160+)
py -3.12 -m pytest

# Specific module
py -3.12 -m pytest tests/services/ -v

# With coverage
py -3.12 -m pytest --cov=app --cov-report=term-missing

# Integration tests (requires PostgreSQL)
TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/push_notifications_test py -3.12 -m pytest tests/integration/ -v
```

---

## Configuration

### Firebase
1. Go to [Firebase Console](https://console.firebase.google.com/)
2. Project Settings → Service Accounts → Generate New Private Key
3. Save the JSON file as `backend/secret/your-key.json`
4. Set in `.env`:
   ```
   FIREBASE_ENABLED=true
   FIREBASE_PROJECT_ID=your-project-id
   FIREBASE_CREDENTIALS=secret/your-key.json
   ```

### Database
The project uses PostgreSQL with asyncpg. Migrations are managed by Alembic:
```powershell
alembic upgrade head      # apply migrations
alembic downgrade -1      # rollback last
alembic revision --autogenerate -m "description"  # create new migration
```

### Environment Variables
See `.env.example` for all available options. Key ones:

| Variable | Description | Default |
|----------|-------------|---------|
| `DATABASE_ASYNC_URL` | Async PostgreSQL DSN | (required) |
| `DATABASE_SYNC_URL` | Sync DSN for Alembic | (required) |
| `CELERY_BROKER_URL` | Redis broker URL | `memory://` |
| `AUTH_SECRET_KEY` | JWT signing key (32+ chars) | (required) |
| `FIREBASE_PROJECT_ID` | Firebase project ID | (required) |
| `FIREBASE_CREDENTIALS` | Path to service-account JSON | (required) |

---

## Deployment

### Docker (recommended)
```powershell
cd backend
docker compose up -d --build
```

### Manual
```powershell
# Terminal 1: API
$env:CELERY_BROKER_URL="redis://localhost:6379/2"
py -3.12 -m uvicorn app.main:app --host 0.0.0.0 --port 8001

# Terminal 2: Worker
$env:CELERY_BROKER_URL="redis://localhost:6379/2"
py -3.12 -m celery -A app.workers.celery_app worker --loglevel=INFO --pool=solo
```

---

## License

MIT — see [LICENSE](backend/LICENSE).
