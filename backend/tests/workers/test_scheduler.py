"""Tests for :mod:`app.workers.scheduler` — :class:`NotificationScheduler`.

Coverage:

* ``schedule_now`` — task_id auto-generated, status SCHEDULED,
  queue = ``NOTIFICATION_QUEUE``, ``scheduled_time`` ≈ now;
* ``schedule_at`` — ETA passed through, scheduled_time matches
  the supplied ``datetime``, naive datetimes are coerced to UTC;
* ``schedule_after`` — countdown passed through,
  ``scheduled_time ≈ now + seconds``;
* ``cancel_schedule`` — status flips to CANCELLED; the
  already-cancelled case raises ``ScheduleCancelledException``;
  missing task_id raises ``ScheduleNotFoundException``;
* ``reschedule`` — cancel + new task, new task_id, new status
  SCHEDULED; old schedule stays in store; missing task_id
  raises; missing ``when`` / ``seconds`` raises;
* ``get_schedule`` / ``list_schedules`` — read paths;
* input validation — empty ``notification_id`` / ``task_name`` /
  ``queue``; non-numeric ``seconds``; negative ``seconds``;
  non-datetime ``when``;
* :class:`celery.result.AsyncResult` integration — the
  schedule's ``task_id`` matches the AsyncResult's ``id``;
  the Celery task's state is ``PENDING`` when no worker is
  running (in-process memory broker).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from celery.result import AsyncResult

import app.workers as _pkg
from app.workers.celery_app import (
    NOTIFICATION_QUEUE,
    RETRY_QUEUE,
    CeleryManager,
    set_celery_manager,
)
from app.workers.schedule_manager import ScheduleManager
from app.workers.schedule_models import (
    ScheduleCancelledException,
    ScheduleException,
    ScheduleInfo,
    ScheduleNotFoundException,
    ScheduleStatus,
)
from app.workers.scheduler import (
    DEFAULT_TASK_NAME,
    NotificationScheduler,
)

#: A real, registered task from Module 6.2 — exists in the
#: module-level Celery app. Used as the dispatch target.
TEST_TASK_NAME = "app.workers.health_check"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _reset_singleton() -> None:
    set_celery_manager(None)
    yield
    set_celery_manager(None)


@pytest.fixture
def store() -> ScheduleManager:
    return ScheduleManager()


@pytest.fixture
def scheduler(store: ScheduleManager) -> NotificationScheduler:
    return NotificationScheduler(manager=store)


# ---------------------------------------------------------------------------
# schedule_now
# ---------------------------------------------------------------------------


class TestScheduleNow:
    def test_returns_schedule_info(self, scheduler: NotificationScheduler) -> None:
        info = scheduler.schedule_now("nid-1")
        assert isinstance(info, ScheduleInfo)
        assert info.notification_id == "nid-1"
        assert info.status == ScheduleStatus.SCHEDULED
        assert info.queue == NOTIFICATION_QUEUE

    def test_task_id_is_string(self, scheduler: NotificationScheduler) -> None:
        info = scheduler.schedule_now("nid")
        assert isinstance(info.task_id, str)
        assert info.task_id  # non-empty

    def test_custom_task_id(self, scheduler: NotificationScheduler) -> None:
        info = scheduler.schedule_now(
            "nid", task_name=TEST_TASK_NAME, task_id="custom-id-1"
        )
        assert info.task_id == "custom-id-1"

    def test_custom_queue(self, scheduler: NotificationScheduler) -> None:
        info = scheduler.schedule_now("nid", task_name=TEST_TASK_NAME, queue=RETRY_QUEUE)
        assert info.queue == RETRY_QUEUE

    def test_scheduled_time_is_now(
        self, scheduler: NotificationScheduler
    ) -> None:
        before = datetime.now(UTC)
        info = scheduler.schedule_now("nid")
        after = datetime.now(UTC)
        assert before <= info.scheduled_time <= after

    def test_stored_in_manager(
        self, scheduler: NotificationScheduler, store: ScheduleManager
    ) -> None:
        info = scheduler.schedule_now("nid")
        assert store.get(info.task_id) is info

    def test_default_task_name(self, scheduler: NotificationScheduler) -> None:
        # ponytail: the default task name is the future
        # Module-7 task. We just check it's a non-empty
        # string — the actual task does not have to exist
        # in the worker (we are testing the scheduler, not
        # the worker).
        info = scheduler.schedule_now("nid")
        # The schedule does not store the task name (it is
        # known by the caller), but the default constant is
        # exported.
        assert DEFAULT_TASK_NAME == "app.workers.deliver_notification"
        assert info.task_id  # task_id was returned

    def test_invalid_empty_notification_id(
        self, scheduler: NotificationScheduler
    ) -> None:
        with pytest.raises(ScheduleException) as exc_info:
            scheduler.schedule_now("")
        assert exc_info.value.code == "empty_notification_id"

    def test_invalid_empty_task_name(
        self, scheduler: NotificationScheduler
    ) -> None:
        with pytest.raises(ScheduleException) as exc_info:
            scheduler.schedule_now("nid", task_name="")
        assert exc_info.value.code == "empty_task_name"

    def test_invalid_empty_queue(
        self, scheduler: NotificationScheduler
    ) -> None:
        with pytest.raises(ScheduleException) as exc_info:
            scheduler.schedule_now("nid", queue="")
        assert exc_info.value.code == "empty_queue"


# ---------------------------------------------------------------------------
# schedule_at
# ---------------------------------------------------------------------------


class TestScheduleAt:
    def test_returns_schedule_info(self, scheduler: NotificationScheduler) -> None:
        when = datetime.now(UTC) + timedelta(minutes=5)
        info = scheduler.schedule_at("nid", when, task_name=TEST_TASK_NAME)
        assert info.notification_id == "nid"
        assert info.status == ScheduleStatus.SCHEDULED

    def test_scheduled_time_matches_when(
        self, scheduler: NotificationScheduler
    ) -> None:
        when = datetime.now(UTC) + timedelta(minutes=5)
        info = scheduler.schedule_at("nid", when, task_name=TEST_TASK_NAME)
        assert info.scheduled_time == when

    def test_naive_datetime_treated_as_utc(
        self, scheduler: NotificationScheduler
    ) -> None:
        naive = datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=1)
        info = scheduler.schedule_at("nid", naive, task_name=TEST_TASK_NAME)
        # Coerced to UTC → tzinfo is set.
        assert info.scheduled_time.tzinfo is not None
        assert info.scheduled_time.utcoffset().total_seconds() == 0

    def test_aware_datetime_passed_through(
        self, scheduler: NotificationScheduler
    ) -> None:
        when = datetime.now(UTC) + timedelta(hours=1)
        info = scheduler.schedule_at("nid", when, task_name=TEST_TASK_NAME)
        assert info.scheduled_time == when

    def test_invalid_when_type(self, scheduler: NotificationScheduler) -> None:
        with pytest.raises(ScheduleException) as exc_info:
            scheduler.schedule_at("nid", "2026-01-01")  # type: ignore[arg-type]
        assert exc_info.value.code == "invalid_when"

    def test_stored_in_manager(
        self, scheduler: NotificationScheduler, store: ScheduleManager
    ) -> None:
        when = datetime.now(UTC) + timedelta(minutes=1)
        info = scheduler.schedule_at("nid", when, task_name=TEST_TASK_NAME)
        assert store.get(info.task_id) is info


# ---------------------------------------------------------------------------
# schedule_after
# ---------------------------------------------------------------------------


class TestScheduleAfter:
    def test_returns_schedule_info(self, scheduler: NotificationScheduler) -> None:
        info = scheduler.schedule_after("nid", 5, task_name=TEST_TASK_NAME)
        assert info.notification_id == "nid"
        assert info.status == ScheduleStatus.SCHEDULED

    def test_scheduled_time_is_now_plus_seconds(
        self, scheduler: NotificationScheduler
    ) -> None:
        before = datetime.now(UTC)
        info = scheduler.schedule_after("nid", 5, task_name=TEST_TASK_NAME)
        after = datetime.now(UTC)
        expected_min = before + timedelta(seconds=5)
        expected_max = after + timedelta(seconds=5)
        assert expected_min <= info.scheduled_time <= expected_max

    def test_zero_seconds_is_allowed(
        self, scheduler: NotificationScheduler
    ) -> None:
        info = scheduler.schedule_after("nid", 0, task_name=TEST_TASK_NAME)
        assert info.status == ScheduleStatus.SCHEDULED

    def test_fractional_seconds(self, scheduler: NotificationScheduler) -> None:
        info = scheduler.schedule_after("nid", 0.5, task_name=TEST_TASK_NAME)
        assert info.status == ScheduleStatus.SCHEDULED

    def test_negative_seconds_rejected(
        self, scheduler: NotificationScheduler
    ) -> None:
        with pytest.raises(ScheduleException) as exc_info:
            scheduler.schedule_after("nid", -1, task_name=TEST_TASK_NAME)
        assert exc_info.value.code == "negative_seconds"

    def test_non_numeric_seconds_rejected(
        self, scheduler: NotificationScheduler
    ) -> None:
        with pytest.raises(ScheduleException) as exc_info:
            scheduler.schedule_after("nid", "5", task_name=TEST_TASK_NAME)  # type: ignore[arg-type]
        assert exc_info.value.code == "invalid_seconds"

    def test_bool_seconds_rejected(
        self, scheduler: NotificationScheduler
    ) -> None:
        # ``bool`` is a subclass of ``int``; the scheduler
        # explicitly rejects it so ``True`` / ``False`` do
        # not silently mean ``1`` / ``0``.
        with pytest.raises(ScheduleException) as exc_info:
            scheduler.schedule_after("nid", True, task_name=TEST_TASK_NAME)  # type: ignore[arg-type]
        assert exc_info.value.code == "invalid_seconds"


# ---------------------------------------------------------------------------
# cancel_schedule
# ---------------------------------------------------------------------------


class TestCancelSchedule:
    def test_cancels_existing_schedule(
        self, scheduler: NotificationScheduler
    ) -> None:
        scheduler.schedule_now("nid", task_name=TEST_TASK_NAME, task_id="c-1")
        cancelled = scheduler.cancel_schedule("c-1")
        assert cancelled.task_id == "c-1"
        assert cancelled.status == ScheduleStatus.CANCELLED

    def test_cancellation_is_persisted(
        self, scheduler: NotificationScheduler
    ) -> None:
        scheduler.schedule_now("nid", task_name=TEST_TASK_NAME, task_id="c-1")
        scheduler.cancel_schedule("c-1")
        # Re-fetch: status is CANCELLED.
        info = scheduler.get_schedule("c-1")
        assert info.status == ScheduleStatus.CANCELLED

    def test_cancel_already_cancelled_raises(
        self, scheduler: NotificationScheduler
    ) -> None:
        scheduler.schedule_now("nid", task_name=TEST_TASK_NAME, task_id="c-2")
        scheduler.cancel_schedule("c-2")
        with pytest.raises(ScheduleCancelledException) as exc_info:
            scheduler.cancel_schedule("c-2")
        assert exc_info.value.code == "already_cancelled"

    def test_cancel_unknown_raises_not_found(
        self, scheduler: NotificationScheduler
    ) -> None:
        with pytest.raises(ScheduleNotFoundException):
            scheduler.cancel_schedule("nope")

    def test_cancel_calls_revoke_on_underlying_result(
        self, scheduler: NotificationScheduler
    ) -> None:
        # The Celery-side ``AsyncResult.revoke()`` is invoked
        # with the right task_id. The in-process memory
        # broker does not propagate the revoke to a state
        # machine, so we only assert the call happened.
        info = scheduler.schedule_now(
            "nid", task_name=TEST_TASK_NAME, task_id="rev-1"
        )
        with patch("app.workers.scheduler.AsyncResult") as mock_cls:
            mock_ar = MagicMock()
            mock_cls.return_value = mock_ar
            scheduler.cancel_schedule("rev-1")
        mock_cls.assert_called_once_with(
            info.task_id, app=scheduler.celery_manager.app
        )
        mock_ar.revoke.assert_called_once()

    def test_cancel_revoke_failure_translates_to_typed(
        self, scheduler: NotificationScheduler
    ) -> None:
        """A ``revoke()`` failure is wrapped in :class:`ScheduleException`."""
        scheduler.schedule_now("nid", task_name=TEST_TASK_NAME, task_id="rev-2")
        with patch("app.workers.scheduler.AsyncResult") as mock_cls:
            mock_ar = MagicMock()
            mock_ar.revoke.side_effect = RuntimeError("broker down")
            mock_cls.return_value = mock_ar
            with pytest.raises(ScheduleException) as exc_info:
                scheduler.cancel_schedule("rev-2")
        assert exc_info.value.code == "revoke_failed"
        # The schedule status is NOT changed when revoke
        # fails (so the caller can retry).
        assert scheduler.get_schedule("rev-2").status == ScheduleStatus.SCHEDULED


# ---------------------------------------------------------------------------
# reschedule
# ---------------------------------------------------------------------------


class TestReschedule:
    def test_reschedule_with_when(
        self, scheduler: NotificationScheduler
    ) -> None:
        original = scheduler.schedule_now(
            "nid", task_name=TEST_TASK_NAME, task_id="r-1"
        )
        when = datetime.now(UTC) + timedelta(minutes=10)
        new_info = scheduler.reschedule("r-1", when=when)
        # New task_id
        assert new_info.task_id != original.task_id
        # Same notification_id
        assert new_info.notification_id == original.notification_id
        # Status SCHEDULED
        assert new_info.status == ScheduleStatus.SCHEDULED
        # New scheduled_time matches `when`
        assert new_info.scheduled_time == when

    def test_reschedule_with_seconds(
        self, scheduler: NotificationScheduler
    ) -> None:
        original = scheduler.schedule_now(
            "nid", task_name=TEST_TASK_NAME, task_id="r-2"
        )
        new_info = scheduler.reschedule("r-2", seconds=20)
        assert new_info.task_id != original.task_id
        assert new_info.notification_id == original.notification_id
        assert new_info.status == ScheduleStatus.SCHEDULED

    def test_reschedule_cancels_old(
        self, scheduler: NotificationScheduler
    ) -> None:
        scheduler.schedule_now("nid", task_name=TEST_TASK_NAME, task_id="r-3")
        new_info = scheduler.reschedule("r-3", seconds=15)
        # The old schedule is still in the store (we don't
        # remove it), but its status is now CANCELLED.
        old = scheduler.get_schedule("r-3")
        assert old.status == ScheduleStatus.CANCELLED
        # The new schedule is independent.
        assert scheduler.get_schedule(new_info.task_id).status == ScheduleStatus.SCHEDULED

    def test_reschedule_requires_when_or_seconds(
        self, scheduler: NotificationScheduler
    ) -> None:
        scheduler.schedule_now("nid", task_name=TEST_TASK_NAME, task_id="r-4")
        with pytest.raises(ScheduleException) as exc_info:
            scheduler.reschedule("r-4")
        assert exc_info.value.code == "missing_schedule_time"

    def test_reschedule_unknown_task_raises_not_found(
        self, scheduler: NotificationScheduler
    ) -> None:
        with pytest.raises(ScheduleNotFoundException):
            scheduler.reschedule("nope", seconds=1)

    def test_reschedule_inherits_queue(
        self, scheduler: NotificationScheduler
    ) -> None:
        scheduler.schedule_now(
            "nid", task_name=TEST_TASK_NAME, queue=RETRY_QUEUE, task_id="r-5"
        )
        new_info = scheduler.reschedule("r-5", seconds=10)
        assert new_info.queue == RETRY_QUEUE

    def test_reschedule_with_custom_queue_override(
        self, scheduler: NotificationScheduler
    ) -> None:
        scheduler.schedule_now(
            "nid", task_name=TEST_TASK_NAME, task_id="r-6"
        )
        new_info = scheduler.reschedule("r-6", seconds=5, queue=RETRY_QUEUE)
        assert new_info.queue == RETRY_QUEUE

    def test_reschedule_terminal_state_does_not_overwrite(
        self, scheduler: NotificationScheduler
    ) -> None:
        # A COMPLETED or FAILED schedule must not flip to
        # CANCELLED on reschedule — the cancel step is
        # skipped for terminal states.
        scheduler.schedule_now("nid", task_name=TEST_TASK_NAME, task_id="r-7")
        scheduler._manager.update_status("r-7", ScheduleStatus.COMPLETED)
        new_info = scheduler.reschedule("r-7", seconds=1)
        # Old stays COMPLETED (not CANCELLED).
        assert scheduler.get_schedule("r-7").status == ScheduleStatus.COMPLETED
        # New is SCHEDULED.
        assert new_info.status == ScheduleStatus.SCHEDULED

    def test_reschedule_on_cancelled_works(
        self, scheduler: NotificationScheduler
    ) -> None:
        # Reschedule on an already-cancelled task is a valid
        # use case: cancel the new one, then create.
        scheduler.schedule_now("nid", task_name=TEST_TASK_NAME, task_id="r-8")
        scheduler.cancel_schedule("r-8")
        new_info = scheduler.reschedule("r-8", seconds=2)
        assert new_info.status == ScheduleStatus.SCHEDULED
        # Old stays CANCELLED (not re-CANCELLED).
        assert scheduler.get_schedule("r-8").status == ScheduleStatus.CANCELLED

    def test_reschedule_race_swallows_already_cancelled(
        self, scheduler: NotificationScheduler
    ) -> None:
        """If a concurrent caller cancelled the old task between the
        ``get`` and the ``cancel_schedule`` inside ``reschedule``,
        we still succeed (the schedule is already terminal)."""
        scheduler.schedule_now("nid", task_name=TEST_TASK_NAME, task_id="r-9")

        # First, the old schedule is in SCHEDULED state.
        # The ``reschedule`` path calls ``cancel_schedule``,
        # which raises ``ScheduleCancelledException`` only
        # when the status is already CANCELLED. Force this
        # race by patching ``get`` to return a CANCELLED
        # record the second time around.
        original_get = scheduler._manager.get
        call_count = {"n": 0}

        def racing_get(task_id: str) -> Any:
            call_count["n"] += 1
            if call_count["n"] >= 2:
                # Subsequent calls (inside cancel_schedule)
                # return a CANCELLED record.
                original_get(task_id)
                return scheduler._manager.update_status(
                    task_id, ScheduleStatus.CANCELLED
                )
            return original_get(task_id)

        with patch.object(scheduler._manager, "get", side_effect=racing_get):
            new_info = scheduler.reschedule("r-9", seconds=1)
        assert new_info.status == ScheduleStatus.SCHEDULED


# ---------------------------------------------------------------------------
# get_schedule / list_schedules
# ---------------------------------------------------------------------------


class TestLookup:
    def test_get_schedule_returns_stored(
        self, scheduler: NotificationScheduler
    ) -> None:
        info = scheduler.schedule_now("nid", task_name=TEST_TASK_NAME, task_id="g-1")
        fetched = scheduler.get_schedule("g-1")
        assert fetched is info

    def test_get_schedule_unknown_raises(
        self, scheduler: NotificationScheduler
    ) -> None:
        with pytest.raises(ScheduleNotFoundException):
            scheduler.get_schedule("nope")

    def test_list_schedules_empty(
        self, scheduler: NotificationScheduler
    ) -> None:
        assert scheduler.list_schedules() == []

    def test_list_schedules_returns_all(
        self, scheduler: NotificationScheduler
    ) -> None:
        scheduler.schedule_now("a", task_name=TEST_TASK_NAME, task_id="a")
        scheduler.schedule_now("b", task_name=TEST_TASK_NAME, task_id="b")
        scheduler.schedule_now("c", task_name=TEST_TASK_NAME, task_id="c")
        ids = [s.task_id for s in scheduler.list_schedules()]
        assert ids == ["a", "b", "c"]


# ---------------------------------------------------------------------------
# DI
# ---------------------------------------------------------------------------


class TestDependencyInjection:
    def test_uses_singleton_when_none(
        self, store: ScheduleManager
    ) -> None:
        sch = NotificationScheduler(manager=store)
        assert sch.celery_manager is not None
        # The default factory returns the process-wide
        # manager — verify the wiring works.
        info = sch.schedule_now("nid", task_name=TEST_TASK_NAME, task_id="d-1")
        assert info.task_id == "d-1"

    def test_uses_explicit_celery_manager(
        self, store: ScheduleManager
    ) -> None:
        custom = CeleryManager()
        sch = NotificationScheduler(manager=store, celery_manager=custom)
        assert sch.celery_manager is custom

    def test_uses_explicit_store(self) -> None:
        custom = ScheduleManager()
        sch = NotificationScheduler(manager=custom)
        info = sch.schedule_now("nid", task_name=TEST_TASK_NAME, task_id="d-2")
        assert custom.get("d-2") is info

    def test_manager_property_returns_underlying(self) -> None:
        store = ScheduleManager()
        sch = NotificationScheduler(manager=store)
        assert sch.manager is store


# ---------------------------------------------------------------------------
# Celery integration: AsyncResult round-trip
# ---------------------------------------------------------------------------


class TestCeleryIntegration:
    def test_async_result_uses_same_task_id(
        self, scheduler: NotificationScheduler
    ) -> None:
        info = scheduler.schedule_now(
            "nid", task_name=TEST_TASK_NAME, task_id="ci-1"
        )
        ar = AsyncResult(info.task_id, app=scheduler.celery_manager.app)
        assert ar.id == info.task_id

    def test_async_result_state_is_pending_without_worker(
        self, scheduler: NotificationScheduler
    ) -> None:
        # The in-process memory broker has no worker, so the
        # task sits in PENDING.
        info = scheduler.schedule_now(
            "nid", task_name=TEST_TASK_NAME, task_id="ci-2"
        )
        ar = AsyncResult(info.task_id, app=scheduler.celery_manager.app)
        assert ar.state == "PENDING"

    def test_send_task_failure_translates_to_typed(self) -> None:
        # Force ``app.send_task`` to raise; the scheduler
        # wraps in ``ScheduleException``.
        broken_app = MagicMock()
        broken_app.send_task.side_effect = RuntimeError("broker exploded")
        broken_mgr = CeleryManager(app=broken_app)  # type: ignore[arg-type]
        sch = NotificationScheduler(
            manager=ScheduleManager(), celery_manager=broken_mgr
        )
        with pytest.raises(ScheduleException) as exc_info:
            sch.schedule_now("nid", task_name=TEST_TASK_NAME, task_id="ci-3")
        assert exc_info.value.code == "send_task_failed"


# ---------------------------------------------------------------------------
# Module-level imports
# ---------------------------------------------------------------------------


def test_default_task_name_exported() -> None:
    assert DEFAULT_TASK_NAME == "app.workers.deliver_notification"


def test_scheduler_class_exported_from_package() -> None:
    assert _pkg.NotificationScheduler is NotificationScheduler


def test_schedule_info_exported_from_package() -> None:
    assert _pkg.ScheduleInfo is ScheduleInfo
