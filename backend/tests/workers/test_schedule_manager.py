"""Tests for :mod:`app.workers.schedule_models` and :mod:`app.workers.schedule_manager`.

Coverage:

* :class:`ScheduleStatus` — the enum (5 members, string values);
* :class:`ScheduleInfo` — construction, immutability, ``to_dict`` /
  ``from_dict`` round-trip;
* :class:`ScheduleManager` — 8 public methods + 2 dunders:
  ``add``, ``get`` (raise on miss), ``try_get`` (no raise),
  ``update_status``, ``remove`` (no raise on miss), ``list``,
  ``list_by_notification``, ``clear``;
* the 3 typed exceptions — codes, ``__str__`` / ``__repr__``,
  subclass hierarchy.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.workers.schedule_manager import ScheduleManager
from app.workers.schedule_models import (
    ScheduleCancelledException,
    ScheduleException,
    ScheduleInfo,
    ScheduleNotFoundException,
    ScheduleStatus,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_info(
    task_id: str = "tid",
    notification_id: str = "nid",
    queue: str = "notification",
    status: ScheduleStatus = ScheduleStatus.SCHEDULED,
    scheduled_offset: int = 0,
) -> ScheduleInfo:
    now = datetime.now(UTC)
    return ScheduleInfo(
        task_id=task_id,
        notification_id=notification_id,
        scheduled_time=now + timedelta(seconds=scheduled_offset),
        status=status,
        queue=queue,
        created_at=now,
    )


# ---------------------------------------------------------------------------
# ScheduleStatus
# ---------------------------------------------------------------------------


class TestScheduleStatus:
    def test_members(self) -> None:
        members = {s.value for s in ScheduleStatus}
        assert members == {"scheduled", "queued", "cancelled", "completed", "failed"}

    def test_str_enum(self) -> None:
        # ``str, enum.Enum`` means the value is also a plain str.
        assert ScheduleStatus.SCHEDULED == "scheduled"
        assert isinstance(ScheduleStatus.SCHEDULED, str)


# ---------------------------------------------------------------------------
# ScheduleInfo
# ---------------------------------------------------------------------------


class TestScheduleInfo:
    def test_construction(self) -> None:
        now = datetime.now(UTC)
        info = ScheduleInfo(
            task_id="t1",
            notification_id="n1",
            scheduled_time=now,
            status=ScheduleStatus.SCHEDULED,
            queue="notification",
            created_at=now,
        )
        assert info.task_id == "t1"
        assert info.notification_id == "n1"
        assert info.status == ScheduleStatus.SCHEDULED
        assert info.queue == "notification"

    def test_to_dict_keys(self) -> None:
        info = _make_info()
        d = info.to_dict()
        assert set(d.keys()) == {
            "task_id",
            "notification_id",
            "scheduled_time",
            "status",
            "queue",
            "created_at",
        }
        # All values are JSON-safe primitives.
        for v in d.values():
            assert isinstance(v, (str, int, float, bool, type(None)))

    def test_to_dict_serialises_datetimes_and_status(self) -> None:
        info = _make_info(status=ScheduleStatus.CANCELLED)
        d = info.to_dict()
        assert d["status"] == "cancelled"
        # ISO-8601 with timezone offset.
        assert "T" in d["scheduled_time"]
        assert d["scheduled_time"].endswith("+00:00") or d[
            "scheduled_time"
        ].endswith("Z")

    def test_from_dict_roundtrip(self) -> None:
        original = _make_info(task_id="rt-1", notification_id="rt-n")
        restored = ScheduleInfo.from_dict(original.to_dict())
        assert restored == original

    def test_from_dict_accepts_string_status_value(self) -> None:
        d = {
            "task_id": "x",
            "notification_id": "y",
            "scheduled_time": "2026-01-01T00:00:00+00:00",
            "status": "scheduled",
            "queue": "notification",
            "created_at": "2026-01-01T00:00:00+00:00",
        }
        info = ScheduleInfo.from_dict(d)
        assert info.status == ScheduleStatus.SCHEDULED

    def test_from_dict_accepts_enum_status_value(self) -> None:
        d = {
            "task_id": "x",
            "notification_id": "y",
            "scheduled_time": "2026-01-01T00:00:00+00:00",
            "status": ScheduleStatus.CANCELLED,
            "queue": "notification",
            "created_at": "2026-01-01T00:00:00+00:00",
        }
        info = ScheduleInfo.from_dict(d)
        assert info.status == ScheduleStatus.CANCELLED


# ---------------------------------------------------------------------------
# ScheduleManager — construction
# ---------------------------------------------------------------------------


class TestScheduleManagerBasics:
    def test_empty(self) -> None:
        mgr = ScheduleManager()
        assert len(mgr) == 0
        assert mgr.list() == []

    def test_add_then_len(self) -> None:
        mgr = ScheduleManager()
        mgr.add(_make_info(task_id="a"))
        mgr.add(_make_info(task_id="b"))
        assert len(mgr) == 2

    def test_contains(self) -> None:
        mgr = ScheduleManager()
        mgr.add(_make_info(task_id="present"))
        assert "present" in mgr
        assert "missing" not in mgr

    def test_iter(self) -> None:
        mgr = ScheduleManager()
        mgr.add(_make_info(task_id="a"))
        mgr.add(_make_info(task_id="b"))
        ids = {s.task_id for s in iter(mgr)}
        assert ids == {"a", "b"}


# ---------------------------------------------------------------------------
# ScheduleManager — read
# ---------------------------------------------------------------------------


class TestScheduleManagerRead:
    def test_get_returns_added_record(self) -> None:
        mgr = ScheduleManager()
        info = _make_info(task_id="a")
        mgr.add(info)
        assert mgr.get("a") is info

    def test_get_raises_when_missing(self) -> None:
        mgr = ScheduleManager()
        with pytest.raises(ScheduleNotFoundException) as exc_info:
            mgr.get("nope")
        assert exc_info.value.code == "schedule_not_found"

    def test_try_get_returns_none_when_missing(self) -> None:
        mgr = ScheduleManager()
        assert mgr.try_get("nope") is None

    def test_try_get_returns_record_when_present(self) -> None:
        mgr = ScheduleManager()
        info = _make_info(task_id="a")
        mgr.add(info)
        assert mgr.try_get("a") is info

    def test_list_returns_all_in_insertion_order(self) -> None:
        mgr = ScheduleManager()
        mgr.add(_make_info(task_id="a"))
        mgr.add(_make_info(task_id="b"))
        mgr.add(_make_info(task_id="c"))
        ids = [s.task_id for s in mgr.list()]
        assert ids == ["a", "b", "c"]

    def test_list_by_notification_filters(self) -> None:
        mgr = ScheduleManager()
        mgr.add(_make_info(task_id="a", notification_id="n1"))
        mgr.add(_make_info(task_id="b", notification_id="n2"))
        mgr.add(_make_info(task_id="c", notification_id="n1"))
        n1 = mgr.list_by_notification("n1")
        assert {s.task_id for s in n1} == {"a", "c"}
        assert mgr.list_by_notification("missing") == []

    def test_to_list_dicts(self) -> None:
        mgr = ScheduleManager()
        mgr.add(_make_info(task_id="a"))
        dicts = mgr.to_list_dicts()
        assert len(dicts) == 1
        assert dicts[0]["task_id"] == "a"
        assert dicts[0]["status"] == "scheduled"


# ---------------------------------------------------------------------------
# ScheduleManager — mutate
# ---------------------------------------------------------------------------


class TestScheduleManagerMutate:
    def test_update_status_replaces_with_new_status(self) -> None:
        mgr = ScheduleManager()
        mgr.add(_make_info(task_id="a", status=ScheduleStatus.SCHEDULED))
        updated = mgr.update_status("a", ScheduleStatus.CANCELLED)
        assert updated.status == ScheduleStatus.CANCELLED
        # Preserves the other fields
        assert updated.task_id == "a"
        assert mgr.get("a").status == ScheduleStatus.CANCELLED

    def test_update_status_raises_for_missing_task_id(self) -> None:
        mgr = ScheduleManager()
        with pytest.raises(ScheduleNotFoundException):
            mgr.update_status("nope", ScheduleStatus.CANCELLED)

    def test_update_status_returns_new_instance(self) -> None:
        # ponytail: immutable-style update — the manager
        # builds a new record and replaces the old one in
        # the dict; the old object is left alone.
        mgr = ScheduleManager()
        old = _make_info(task_id="a")
        mgr.add(old)
        new = mgr.update_status("a", ScheduleStatus.COMPLETED)
        assert new is not old
        assert old.status == ScheduleStatus.SCHEDULED
        assert new.status == ScheduleStatus.COMPLETED

    def test_remove_drops_record(self) -> None:
        mgr = ScheduleManager()
        mgr.add(_make_info(task_id="a"))
        mgr.remove("a")
        assert "a" not in mgr

    def test_remove_is_silent_on_missing(self) -> None:
        mgr = ScheduleManager()
        mgr.remove("nope")  # must not raise

    def test_clear_drops_everything(self) -> None:
        mgr = ScheduleManager()
        mgr.add(_make_info(task_id="a"))
        mgr.add(_make_info(task_id="b"))
        mgr.clear()
        assert len(mgr) == 0

    def test_add_overwrites_existing(self) -> None:
        mgr = ScheduleManager()
        mgr.add(_make_info(task_id="a", notification_id="n1"))
        mgr.add(_make_info(task_id="a", notification_id="n2"))
        assert mgr.get("a").notification_id == "n2"
        assert len(mgr) == 1


# ---------------------------------------------------------------------------
# Typed exceptions
# ---------------------------------------------------------------------------


class TestExceptions:
    def test_schedule_exception_default_code(self) -> None:
        exc = ScheduleException("oops")
        assert exc.message == "oops"
        assert exc.code == "ScheduleException"
        assert str(exc) == "oops"

    def test_schedule_exception_explicit_code(self) -> None:
        exc = ScheduleException("oops", code="custom_code")
        assert exc.code == "custom_code"

    def test_schedule_exception_repr(self) -> None:
        exc = ScheduleException("oops", code="c")
        r = repr(exc)
        assert "c" in r
        assert "oops" in r
        assert "ScheduleException" in r

    def test_schedule_cancelled_inherits_schedule(self) -> None:
        exc = ScheduleCancelledException("already")
        assert isinstance(exc, ScheduleException)
        assert exc.code == "ScheduleCancelledException"

    def test_schedule_not_found_inherits_schedule(self) -> None:
        exc = ScheduleNotFoundException("missing")
        assert isinstance(exc, ScheduleException)
        assert exc.code == "ScheduleNotFoundException"
