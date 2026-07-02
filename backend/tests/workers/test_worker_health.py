"""Tests for :mod:`app.workers.health` — :class:`WorkerHealth`.

Coverage:

* :class:`WorkerHealth` — construction (default vs explicit
  manager), property accessors, the five public methods
  (``ping``, ``broker_connected``, ``worker_info``,
  ``registered_queues``, ``registered_tasks``);
* module-level :func:`app.workers.celery_app.get_celery_manager`
  / :func:`set_celery_manager` interaction.
"""

from __future__ import annotations

import pytest

from app.workers.celery_app import (
    DEAD_LETTER_QUEUE,
    NOTIFICATION_QUEUE,
    RETRY_QUEUE,
    CeleryManager,
    get_celery_manager,
    set_celery_manager,
)
from app.workers.celery_config import CeleryConfig
from app.workers.health import WorkerHealth

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _reset_singleton() -> None:
    set_celery_manager(None)
    yield
    set_celery_manager(None)


@pytest.fixture
def health() -> WorkerHealth:
    return WorkerHealth()


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


def test_health_uses_singleton_when_no_manager(health: WorkerHealth) -> None:
    assert health.manager is get_celery_manager()


def test_health_uses_explicit_manager() -> None:
    mgr = CeleryManager()
    h = WorkerHealth(manager=mgr)
    assert h.manager is mgr


def test_health_manager_property(health: WorkerHealth) -> None:
    assert isinstance(health.manager, CeleryManager)


# ---------------------------------------------------------------------------
# ping (in-process liveness; no network)
# ---------------------------------------------------------------------------


def test_ping_returns_true_with_default_manager(health: WorkerHealth) -> None:
    assert health.ping() is True


def test_ping_with_explicit_manager() -> None:
    mgr = CeleryManager()
    h = WorkerHealth(manager=mgr)
    assert h.ping() is True


# ---------------------------------------------------------------------------
# broker_connected (uses memory:// broker by default → True)
# ---------------------------------------------------------------------------


def test_broker_connected_with_memory_broker(health: WorkerHealth) -> None:
    assert health.broker_connected(timeout=1.0) is True


def test_broker_connected_returns_false_for_unreachable_broker() -> None:
    mgr = CeleryManager(
        config=CeleryConfig(broker_url="redis://nonexistent.invalid:1/0"),
    )
    h = WorkerHealth(manager=mgr)
    assert h.broker_connected(timeout=0.1) is False


def test_broker_connected_does_not_propagate_exceptions() -> None:
    """A bad broker URL must never raise; it returns ``False``."""
    mgr = CeleryManager(
        config=CeleryConfig(broker_url="redis://nope.invalid:0/0"),
    )
    h = WorkerHealth(manager=mgr)
    # Must not raise
    result = h.broker_connected(timeout=0.1)
    assert result is False


# ---------------------------------------------------------------------------
# worker_info
# ---------------------------------------------------------------------------


def test_worker_info_shape(health: WorkerHealth) -> None:
    info = health.worker_info()
    expected_keys = {
        "app_name",
        "broker_url",
        "result_backend",
        "default_queue",
        "timezone",
        "enable_utc",
        "task_acks_late",
        "worker_prefetch_multiplier",
        "task_serializer",
        "result_serializer",
        "accept_content",
        "queues",
        "task_count",
        "tasks",
    }
    assert expected_keys.issubset(info.keys())


def test_worker_info_app_name(health: WorkerHealth) -> None:
    info = health.worker_info()
    assert info["app_name"] == "push_notification_workers"


def test_worker_info_default_queue(health: WorkerHealth) -> None:
    info = health.worker_info()
    assert info["default_queue"] == NOTIFICATION_QUEUE


def test_worker_info_serializers(health: WorkerHealth) -> None:
    info = health.worker_info()
    assert info["task_serializer"] == "json"
    assert info["result_serializer"] == "json"


def test_worker_info_utc_and_late_ack(health: WorkerHealth) -> None:
    info = health.worker_info()
    assert info["enable_utc"] is True
    assert info["task_acks_late"] is True


def test_worker_info_includes_all_queues(health: WorkerHealth) -> None:
    info = health.worker_info()
    assert NOTIFICATION_QUEUE in info["queues"]
    assert RETRY_QUEUE in info["queues"]
    assert DEAD_LETTER_QUEUE in info["queues"]


# ---------------------------------------------------------------------------
# registered_queues
# ---------------------------------------------------------------------------


def test_registered_queues(health: WorkerHealth) -> None:
    queues = health.registered_queues()
    assert NOTIFICATION_QUEUE in queues
    assert RETRY_QUEUE in queues
    assert DEAD_LETTER_QUEUE in queues


def test_registered_queues_returns_list(health: WorkerHealth) -> None:
    assert isinstance(health.registered_queues(), list)


# ---------------------------------------------------------------------------
# registered_tasks
# ---------------------------------------------------------------------------


def test_registered_tasks_includes_diagnostic(health: WorkerHealth) -> None:
    tasks = health.registered_tasks()
    assert "app.workers.health_check" in tasks
    assert "app.workers.diagnostic_info" in tasks


def test_registered_tasks_excludes_celery_internals(health: WorkerHealth) -> None:
    tasks = health.registered_tasks()
    assert all(not t.startswith("celery.") for t in tasks)


def test_registered_tasks_returns_sorted_list(health: WorkerHealth) -> None:
    tasks = health.registered_tasks()
    assert tasks == sorted(tasks)


def test_registered_tasks_is_list(health: WorkerHealth) -> None:
    assert isinstance(health.registered_tasks(), list)
