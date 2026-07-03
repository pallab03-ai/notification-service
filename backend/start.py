"""Quick start: API + Celery worker + test push.  Ctrl+C to stop.

Prerequisites (run once)::

    pip install -r requirements.txt
    # PostgreSQL + Redis must be running; .env must be configured.

Usage::

    py -3.12 start.py                        # start + send test push
    py -3.12 start.py --email you@mail.com   # custom target
    py -3.12 start.py --no-push              # services only
"""

from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import sys
import time

from app.database.session import get_session_factory
from app.models.notification import Notification, NotificationStatus, NotificationType, Priority
from app.services.dependencies import get_notification_scheduler

# -------------------------- defaults (edit these) ----------------------------
DEFAULT_EMAIL = "pallabsar@gmail.com"
DEFAULT_TITLE = "Test push"
DEFAULT_BODY = "Push notification works!"
API_PORT = 8001
REDIS_BROKER = "redis://localhost:6379/2"
# -----------------------------------------------------------------------------


def _start_service(cmd: list[str]) -> subprocess.Popen:  # noqa: S603
    env = os.environ.copy()
    env["CELERY_BROKER_URL"] = REDIS_BROKER
    return subprocess.Popen(cmd, env=env)


def start_all() -> tuple[subprocess.Popen, subprocess.Popen]:
    api = _start_service([
        sys.executable, "-m", "uvicorn", "app.main:app",
        "--host", "0.0.0.0", "--port", str(API_PORT),
    ])  # noqa: S104
    worker = _start_service([
        sys.executable, "-m", "celery", "-A", "app.workers.celery_app",
        "worker", "--loglevel=INFO", "--pool=solo",
    ])
    print(f"API:  http://0.0.0.0:{API_PORT}")
    print("Worker: starting (needs ~5s)...")
    time.sleep(6)
    print("Ready.\n")
    return api, worker


async def _send_push(email: str, title: str, body: str) -> str | None:
    factory = get_session_factory()
    async with factory() as s:
        r = await s.execute(
            __import__("sqlalchemy").text("select id from users where email = :email"),
            {"email": email},
        )
        row = r.fetchone()
        if row is None:
            print(f"User not found: {email}")
            return None
        user_id = row[0]

        notif = Notification(
            user_id=user_id,
            title=title,
            body=body,
            notification_type=NotificationType.TRANSACTIONAL,
            priority=Priority.HIGH,
            status=NotificationStatus.QUEUED,
        )
        s.add(notif)
        await s.commit()
        await s.refresh(notif)

        scheduler = get_notification_scheduler()
        scheduler.schedule_now(str(notif.id))

        print(f"Notification: {notif.id} (queued, waiting for delivery...)")
        await asyncio.sleep(8)

        await s.execute(
            __import__("sqlalchemy").text(
                "select status from notifications where id = :id"
            ),
            {"id": notif.id},
        )
        status_row = r = (await s.execute(
            __import__("sqlalchemy").text(
                "select n.status, count(d.id) as devs "
                "from notifications n left join devices d on n.user_id=d.user_id and d.is_active=true "
                "where n.id = :id group by n.status"
            ),
            {"id": notif.id},
        )).fetchone()
        if status_row:
            n_status, dev_count = status_row
            if n_status == "completed":
                print("Delivered. Check your phone.\n")
            else:
                print(f"Status: {n_status} (active devices: {dev_count})\n")
        return str(notif.id)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--email", default=os.environ.get("TEST_EMAIL", DEFAULT_EMAIL))
    ap.add_argument("--title", default=DEFAULT_TITLE)
    ap.add_argument("--body", default=DEFAULT_BODY)
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--api-only", action="store_true", help="API only, no worker")
    ap.add_argument("--port", type=int, default=API_PORT)
    args = ap.parse_args()

    os.environ["CELERY_BROKER_URL"] = REDIS_BROKER

    # Start Redis if not already running
    import subprocess as _sp
    try:
        __import__("redis").from_url("redis://localhost:6379").ping()
    except Exception:
        print("Starting Redis...")
        _sp.Popen(
            [r"C:\Program Files (x86)\Incredibuild\redis-server.exe", "--port", "6379"],
            stdout=_sp.DEVNULL, stderr=_sp.DEVNULL,
        )
        time.sleep(2)

    # Kill stale processes on the target port
    import subprocess as _sp
    _sp.run(
        f'for /f "tokens=5" %a in (\'netstat -ano ^| findstr :{args.port}\') do taskkill /f /pid %a',
        shell=True, stdout=_sp.DEVNULL, stderr=_sp.DEVNULL,
    )

    print("=" * 50)
    print(" Push Notification Backend ".center(50, "="))
    print("=" * 50)

    api = _start_service([
        sys.executable, "-m", "uvicorn", "app.main:app",
        "--host", "0.0.0.0", "--port", str(args.port),  # noqa: S104
    ])
    procs = [api]
    print(f"API:  http://localhost:{args.port}")

    if not args.api_only:
        worker = _start_service([
            sys.executable, "-m", "celery", "-A", "app.workers.celery_app",
            "worker", "--loglevel=INFO", "--pool=solo",
        ])
        procs.append(worker)
        print("Worker: starting...")
        time.sleep(6)
    else:
        time.sleep(3)

    print("Ready.\n")

    if not args.no_push and not args.api_only:
        print(f"Sending to {args.email}...")
        asyncio.run(_send_push(args.email, args.title, args.body))

    try:
        print("Running — press Ctrl+C to stop.")
        api.wait()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            p.wait()
        print("Stopped.")


if __name__ == "__main__":
    main()
