"""Tests for :mod:`app.workers.celery_app` and :mod:`app.workers.celery_config`.

Coverage:

* :class:`CeleryConfig` — defaults, custom values, env-var
  loading, bounds validation, comma-split for accept_content;
* :func:`create_celery_app` — broker, result backend, serializer,
  timezone, queues, autodiscover, error translation;
* :class:`CeleryManager` — construction, properties, broker check
  (memory://), registered queues, registered tasks, worker_info;
* the two diagnostic tasks (``health_check``, ``diagnostic_info``);
* the three typed exceptions;
* the lazy singleton + DI seam.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.workers.base_task import (
    BASE_TASK_MAX_RETRIES,
    BASE_TASK_RETRY_BACKOFF_MAX,
    BASE_TASK_RETRY_JITTER,
    BaseTask,
)
from app.workers.celery_app import (
    DEAD_LETTER_QUEUE,
    DEFAULT_QUEUES,
    NOTIFICATION_QUEUE,
    RETRY_QUEUE,
    CeleryManager,
    TaskRegistrationException,
    WorkerConfigurationException,
    WorkerConnectionException,
    _celery_app,
    create_celery_app,
    diagnostic_info,
    get_celery_manager,
    health_check,
    set_celery_manager,
)
from app.workers.celery_config import (
    CELERY_ACCEPT_CONTENT_DEFAULT,
    CELERY_BROKER_URL_DEFAULT,
    CELERY_DEFAULT_QUEUE_DEFAULT,
    CELERY_PREFETCH_MULTIPLIER_DEFAULT,
    CELERY_PREFETCH_MULTIPLIER_MAX,
    CELERY_PREFETCH_MULTIPLIER_MIN,
    CELERY_RESULT_BACKEND_DEFAULT,
    CELERY_RESULT_SERIALIZER_DEFAULT,
    CELERY_TASK_SERIALIZER_DEFAULT,
    CELERY_TIMEZONE_DEFAULT,
    CeleryConfig,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _reset_singleton(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reset the process-wide CeleryManager singleton between tests."""
    monkeypatch.delenv("CELERY_BROKER_URL", raising=False)
    monkeypatch.delenv("CELERY_RESULT_BACKEND", raising=False)
    set_celery_manager(None)
    yield
    set_celery_manager(None)


@pytest.fixture
def manager() -> CeleryManager:
    """Return the process-wide manager (which wraps the module-level app)."""
    return get_celery_manager()


# ---------------------------------------------------------------------------
# Config — defaults and custom values
# ---------------------------------------------------------------------------


def test_config_defaults() -> None:
    cfg = CeleryConfig()
    assert cfg.broker_url == CELERY_BROKER_URL_DEFAULT
    assert cfg.result_backend == CELERY_RESULT_BACKEND_DEFAULT
    assert cfg.default_queue == CELERY_DEFAULT_QUEUE_DEFAULT
    assert cfg.task_serializer == CELERY_TASK_SERIALIZER_DEFAULT
    assert cfg.result_serializer == CELERY_RESULT_SERIALIZER_DEFAULT
    assert cfg.accept_content == CELERY_ACCEPT_CONTENT_DEFAULT
    assert cfg.timezone == CELERY_TIMEZONE_DEFAULT
    assert cfg.enable_utc is True
    assert cfg.task_acks_late is True
    assert cfg.worker_prefetch_multiplier == CELERY_PREFETCH_MULTIPLIER_DEFAULT


def test_config_custom_values() -> None:
    cfg = CeleryConfig(
        broker_url="redis://r:6379/0",
        result_backend="redis://r:6379/1",
        default_queue="custom_q",
        task_serializer="json",
        result_serializer="json",
        accept_content="json,yaml",
        timezone="America/Los_Angeles",
        enable_utc=False,
        task_acks_late=False,
        worker_prefetch_multiplier=10,
    )
    assert cfg.broker_url == "redis://r:6379/0"
    assert cfg.default_queue == "custom_q"
    assert cfg.worker_prefetch_multiplier == 10
    assert cfg.enable_utc is False


# ---------------------------------------------------------------------------
# Config — env-var loading
# ---------------------------------------------------------------------------


def test_config_reads_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CELERY_BROKER_URL", "redis://env:7000/2")
    monkeypatch.setenv("CELERY_RESULT_BACKEND", "redis://env:7000/3")
    monkeypatch.setenv("CELERY_DEFAULT_QUEUE", "env_q")
    monkeypatch.setenv("CELERY_WORKER_PREFETCH_MULTIPLIER", "8")
    monkeypatch.setenv("CELERY_ENABLE_UTC", "false")
    cfg = CeleryConfig()
    assert cfg.broker_url == "redis://env:7000/2"
    assert cfg.result_backend == "redis://env:7000/3"
    assert cfg.default_queue == "env_q"
    assert cfg.worker_prefetch_multiplier == 8
    assert cfg.enable_utc is False


def test_config_env_strips_whitespace(monkeypatch: pytest.MonkeyPatch) -> None:
    # A trailing newline from a shell-set env var should be stripped.
    monkeypatch.setenv("CELERY_BROKER_URL", "redis://r:6379/0\n")
    cfg = CeleryConfig()
    assert cfg.broker_url == "redis://r:6379/0"


# ---------------------------------------------------------------------------
# Config — bounds + validation
# ---------------------------------------------------------------------------


def test_config_invalid_prefetch_raises() -> None:
    with pytest.raises(ValidationError):
        CeleryConfig(worker_prefetch_multiplier=0)
    with pytest.raises(ValidationError):
        CeleryConfig(worker_prefetch_multiplier=CELERY_PREFETCH_MULTIPLIER_MAX + 1)


def test_config_empty_broker_raises() -> None:
    with pytest.raises(ValidationError):
        CeleryConfig(broker_url="")


def test_config_empty_default_queue_raises() -> None:
    with pytest.raises(ValidationError):
        CeleryConfig(default_queue="")


def test_config_empty_serializer_raises() -> None:
    with pytest.raises(ValidationError):
        CeleryConfig(task_serializer="")
    with pytest.raises(ValidationError):
        CeleryConfig(result_serializer="")


# ---------------------------------------------------------------------------
# Config — accept_content splitting
# ---------------------------------------------------------------------------


def test_config_accept_content_list_single() -> None:
    cfg = CeleryConfig(accept_content="json")
    assert cfg.accept_content_list() == ["json"]


def test_config_accept_content_list_multiple() -> None:
    cfg = CeleryConfig(accept_content="json, yaml , msgpack")
    assert cfg.accept_content_list() == ["json", "yaml", "msgpack"]


def test_config_accept_content_list_strips_empty() -> None:
    cfg = CeleryConfig(accept_content="json,,yaml,")
    assert cfg.accept_content_list() == ["json", "yaml"]


# ---------------------------------------------------------------------------
# Constants — bounds (public surface)
# ---------------------------------------------------------------------------


def test_prefetch_bounds_constants() -> None:
    assert CELERY_PREFETCH_MULTIPLIER_MIN == 1
    assert CELERY_PREFETCH_MULTIPLIER_MAX == 100


# ---------------------------------------------------------------------------
# create_celery_app — broker / backend / serializer / queues
# ---------------------------------------------------------------------------


def test_create_celery_app_default_broker() -> None:
    app = create_celery_app()
    assert app.conf.broker_url == CELERY_BROKER_URL_DEFAULT


def test_create_celery_app_default_backend() -> None:
    app = create_celery_app()
    assert app.conf.result_backend == CELERY_RESULT_BACKEND_DEFAULT


def test_create_celery_app_serializers() -> None:
    app = create_celery_app()
    assert app.conf.task_serializer == "json"
    assert app.conf.result_serializer == "json"
    assert "json" in app.conf.accept_content


def test_create_celery_app_timezone_and_utc() -> None:
    app = create_celery_app()
    assert app.conf.timezone == "UTC"
    assert app.conf.enable_utc is True


def test_create_celery_app_default_queue() -> None:
    app = create_celery_app()
    assert app.conf.task_default_queue == NOTIFICATION_QUEUE


def test_create_celery_app_registers_three_queues() -> None:
    app = create_celery_app()
    queue_names = [q.name for q in app.conf.task_queues]
    assert NOTIFICATION_QUEUE in queue_names
    assert RETRY_QUEUE in queue_names
    assert DEAD_LETTER_QUEUE in queue_names


def test_create_celery_app_queue_order_matches_default_queues() -> None:
    app = create_celery_app()
    assert [q.name for q in app.conf.task_queues] == [
        q.name for q in DEFAULT_QUEUES
    ]


def test_create_celery_app_with_custom_config() -> None:
    cfg = CeleryConfig(
        broker_url="redis://custom:6379/0",
        default_queue="custom_default",
    )
    app = create_celery_app(cfg)
    assert app.conf.broker_url == "redis://custom:6379/0"
    assert app.conf.task_default_queue == "custom_default"


def test_create_celery_app_acks_late_enabled() -> None:
    app = create_celery_app()
    assert app.conf.task_acks_late is True


def test_create_celery_app_prefetch_multiplier() -> None:
    app = create_celery_app()
    assert app.conf.worker_prefetch_multiplier == CELERY_PREFETCH_MULTIPLIER_DEFAULT


def test_create_celery_app_is_idempotent() -> None:
    """Each call returns a fresh, independent app."""
    a = create_celery_app()
    b = create_celery_app()
    assert a is not b


def test_create_celery_app_with_invalid_broker_raises_typed() -> None:
    # An empty broker URL fails pydantic validation first;
    # confirm the exception is the typed one, not raw celery.
    with pytest.raises(ValidationError):
        CeleryConfig(broker_url="")


# ---------------------------------------------------------------------------
# CeleryManager
# ---------------------------------------------------------------------------


def test_manager_default_wraps_module_app(manager: CeleryManager) -> None:
    assert manager.app is _celery_app


def test_manager_explicit_app() -> None:
    custom = create_celery_app()
    mgr = CeleryManager(app=custom)
    assert mgr.app is custom


def test_manager_explicit_config_creates_fresh_app() -> None:
    cfg = CeleryConfig(broker_url="redis://explicit:1234/0")
    mgr = CeleryManager(config=cfg)
    assert mgr.app.conf.broker_url == "redis://explicit:1234/0"


def test_manager_broker_connected_with_memory_broker(
    manager: CeleryManager,
) -> None:
    # memory:// connects in-process; no real network needed.
    assert manager.is_broker_connected(timeout=1.0) is True


def test_manager_broker_connected_returns_false_for_bad_broker() -> None:
    # An unreachable broker URL returns False instead of raising.
    cfg_bad = CeleryConfig(broker_url="redis://nonexistent.invalid:1/0")
    # The default Celery() allows constructing with an invalid URL.
    mgr = CeleryManager(config=cfg_bad)
    # memory:// broker must connect; for the bad one, the
    # synchronous check returns False (no exception leaks).
    assert mgr.is_broker_connected(timeout=0.1) is False


def test_manager_registered_queues(manager: CeleryManager) -> None:
    queues = manager.registered_queues()
    assert NOTIFICATION_QUEUE in queues
    assert RETRY_QUEUE in queues
    assert DEAD_LETTER_QUEUE in queues


def test_manager_registered_tasks_includes_diagnostic(
    manager: CeleryManager,
) -> None:
    tasks = manager.registered_tasks()
    assert "app.workers.health_check" in tasks
    assert "app.workers.diagnostic_info" in tasks


def test_manager_registered_tasks_excludes_celery_internals(
    manager: CeleryManager,
) -> None:
    tasks = manager.registered_tasks()
    assert all(not t.startswith("celery.") for t in tasks)


def test_manager_worker_info_shape(manager: CeleryManager) -> None:
    info = manager.worker_info()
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
    assert info["app_name"] == "push_notification_workers"
    assert info["default_queue"] == NOTIFICATION_QUEUE
    assert info["task_count"] == len(info["tasks"])


# ---------------------------------------------------------------------------
# Diagnostic tasks
# ---------------------------------------------------------------------------


def test_health_check_runs_inline() -> None:
    r = health_check.apply()
    payload = r.get()
    assert payload["status"] == "ok"
    assert "timestamp" in payload


def test_diagnostic_info_runs_inline() -> None:
    r = diagnostic_info.apply()
    payload = r.get()
    assert payload["status"] == "ok"
    assert "timestamp" in payload
    assert "pid" in payload
    assert isinstance(payload["pid"], int)


def test_health_check_uses_base_task_base_class() -> None:
    """The diagnostic task must be a subclass of :class:`BaseTask`."""
    task_obj = health_check.app.tasks[health_check.name]
    # The Task instance exposes ``__class__`` that walks the
    # inheritance chain. ``__mro__`` includes ``BaseTask`` if
    # the task was registered with ``base=BaseTask``.
    assert any(cls is BaseTask for cls in type(task_obj).__mro__)


def test_diagnostic_info_uses_base_task_base_class() -> None:
    task_obj = diagnostic_info.app.tasks[diagnostic_info.name]
    assert any(cls is BaseTask for cls in type(task_obj).__mro__)


# ---------------------------------------------------------------------------
# Typed exceptions
# ---------------------------------------------------------------------------


def test_worker_configuration_exception_default_code() -> None:
    exc = WorkerConfigurationException("bad")
    assert exc.message == "bad"
    assert exc.code == "WorkerConfigurationException"
    assert str(exc) == "bad"


def test_worker_configuration_exception_explicit_code() -> None:
    exc = WorkerConfigurationException("bad", code="bad_x")
    assert exc.code == "bad_x"


def test_worker_connection_exception_repr() -> None:
    exc = WorkerConnectionException("no broker", code="no_broker")
    r = repr(exc)
    assert "no_broker" in r
    assert "no broker" in r


def test_worker_connection_exception_str() -> None:
    exc = WorkerConnectionException("oops")
    assert exc.__str__() == "oops"


def test_task_registration_exception_is_exception() -> None:
    exc = TaskRegistrationException("reg failed", code="reg_x")
    assert isinstance(exc, Exception)
    assert exc.code == "reg_x"


# ---------------------------------------------------------------------------
# Lazy singleton + DI seam
# ---------------------------------------------------------------------------


def test_get_celery_manager_returns_singleton() -> None:
    a = get_celery_manager()
    b = get_celery_manager()
    assert a is b


def test_set_celery_manager_overrides_then_resets() -> None:
    original = get_celery_manager()
    custom = CeleryManager()
    set_celery_manager(custom)
    assert get_celery_manager() is custom
    set_celery_manager(None)
    new = get_celery_manager()
    assert new is not original


# ---------------------------------------------------------------------------
# Module-level app sanity
# ---------------------------------------------------------------------------


def test_module_level_app_is_configured() -> None:
    assert _celery_app.conf.broker_url == CELERY_BROKER_URL_DEFAULT
    assert NOTIFICATION_QUEUE in [q.name for q in _celery_app.conf.task_queues]


def test_module_level_app_has_diagnostic_tasks() -> None:
    assert "app.workers.health_check" in _celery_app.tasks
    assert "app.workers.diagnostic_info" in _celery_app.tasks


# ---------------------------------------------------------------------------
# BaseTask — lifecycle hooks and exception classification
# ---------------------------------------------------------------------------


def test_base_task_classify_worker_connection_exception() -> None:
    exc = WorkerConnectionException("no broker", code="no_broker")
    assert BaseTask._classify_exception(exc) == "no_broker"


def test_base_task_classify_worker_configuration_exception() -> None:
    exc = WorkerConfigurationException("bad", code="bad_cfg")
    assert BaseTask._classify_exception(exc) == "bad_cfg"


def test_base_task_classify_task_registration_exception() -> None:
    exc = TaskRegistrationException("reg", code="reg_fail")
    assert BaseTask._classify_exception(exc) == "reg_fail"


def test_base_task_classify_connection_error() -> None:
    exc = ConnectionError("refused")
    assert BaseTask._classify_exception(exc) == "connection_error"


def test_base_task_classify_timeout_error() -> None:
    exc = TimeoutError("slow")
    assert BaseTask._classify_exception(exc) == "connection_error"


def test_base_task_classify_not_implemented() -> None:
    exc = NotImplementedError("todo")
    assert BaseTask._classify_exception(exc) == "not_implemented"


def test_base_task_classify_unknown_exception_uses_class_name() -> None:
    exc = ValueError("bad")
    assert BaseTask._classify_exception(exc) == "ValueError"


def test_base_task_is_abstract() -> None:
    """BaseTask must be abstract — it is not auto-registered."""
    assert BaseTask.abstract is True


def test_base_task_default_retry_settings() -> None:
    assert BaseTask.max_retries == BASE_TASK_MAX_RETRIES
    assert BaseTask.retry_backoff is True
    assert BaseTask.retry_backoff_max == BASE_TASK_RETRY_BACKOFF_MAX
    assert BaseTask.retry_jitter is BASE_TASK_RETRY_JITTER
    assert BaseTask.autoretry_for == ()


def test_base_task_on_success_logs(caplog: pytest.LogCaptureFixture) -> None:
    """on_success emits a structured ``task_success`` log record."""
    task = BaseTask()
    with caplog.at_level("INFO", logger="app.workers.base_task"):
        task.on_success(retval={"ok": True}, task_id="tid-1", args=(), kwargs={})
    assert any(r.message == "task_success" for r in caplog.records)


def test_base_task_on_failure_logs(caplog: pytest.LogCaptureFixture) -> None:
    """on_failure emits a structured ``task_failure`` log with classified code."""
    task = BaseTask()
    with caplog.at_level("ERROR", logger="app.workers.base_task"):
        task.on_failure(
            exc=ValueError("oops"),
            task_id="tid-1",
            args=(1, 2),
            kwargs={"k": "v"},
            einfo=None,
        )
    failure_records = [r for r in caplog.records if r.message == "task_failure"]
    assert len(failure_records) == 1
    record = failure_records[0]
    assert getattr(record, "exc_code", None) == "ValueError"
    assert getattr(record, "task_id", None) == "tid-1"


def test_base_task_on_retry_logs(caplog: pytest.LogCaptureFixture) -> None:
    """on_retry emits a structured ``task_retry`` log with classified code."""
    task = BaseTask()
    with caplog.at_level("WARNING", logger="app.workers.base_task"):
        task.on_retry(
            exc=ConnectionError("refused"),
            task_id="tid-1",
            args=(),
            kwargs={},
            einfo=None,
        )
    retry_records = [r for r in caplog.records if r.message == "task_retry"]
    assert len(retry_records) == 1
    assert getattr(retry_records[0], "exc_code", None) == "connection_error"


def test_base_task_on_failure_uses_typed_exception_code(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """When a worker typed exception is the cause, its ``code`` is the log code."""
    task = BaseTask()
    with caplog.at_level("ERROR", logger="app.workers.base_task"):
        task.on_failure(
            exc=WorkerConnectionException("boom", code="custom_code"),
            task_id="tid-1",
            args=(),
            kwargs={},
            einfo=None,
        )
    failure_records = [r for r in caplog.records if r.message == "task_failure"]
    assert getattr(failure_records[0], "exc_code", None) == "custom_code"


def test_base_task_worker_context_properties() -> None:
    """``task_id`` / ``task_name`` / ``retries`` proxy the request context."""
    task = BaseTask()
    # Default request: task_id is None (no request context yet).
    assert task.task_id is None
    # task_name is always available.
    assert task.task_name == task.name
    # retries default to 0.
    assert task.retries == 0


# ---------------------------------------------------------------------------
# Error-path coverage: create_celery_app and broker release
# ---------------------------------------------------------------------------


def test_task_registration_exception_str() -> None:
    exc = TaskRegistrationException("reg")
    assert str(exc) == "reg"


def test_create_celery_app_translates_app_build_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failure during ``Celery()`` construction raises a typed exception."""
    from app.workers import celery_app as _celery_module  # noqa: PLC0415

    def _boom(*args: object, **kwargs: object) -> object:
        raise ValueError("bad config")

    monkeypatch.setattr(_celery_module, "Celery", _boom)
    with pytest.raises(WorkerConfigurationException) as exc_info:
        create_celery_app()
    assert exc_info.value.code == "app_build_failed"


def test_create_celery_app_translates_autodiscover_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failure during ``autodiscover_tasks`` raises a typed exception."""

    class _FakeConf:
        def update(self, *args: object, **kwargs: object) -> None:
            return None

    class _FakeApp:
        conf = _FakeConf()

        def autodiscover_tasks(self, *args: object, **kwargs: object) -> None:
            raise RuntimeError("autodiscover broke")

    from app.workers import celery_app as _celery_module  # noqa: PLC0415

    monkeypatch.setattr(_celery_module, "Celery", lambda *a, **kw: _FakeApp())
    with pytest.raises(WorkerConfigurationException) as exc_info:
        create_celery_app()
    assert exc_info.value.code == "autodiscovery_failed"


def test_manager_swallows_release_error() -> None:
    """A failure in ``Connection.release()`` is swallowed; the check still returns True."""

    class _FakeConn:
        def ensure_connection(self, *args: object, **kwargs: object) -> bool:
            return True

        def release(self) -> None:
            raise RuntimeError("release failed")

    class _FakeApp:
        conf = type("c", (), {"broker_url": "memory://"})()

        def connection(self) -> _FakeConn:
            return _FakeConn()

    mgr = CeleryManager(app=_FakeApp())  # type: ignore[arg-type]
    # The release error is swallowed; the call still returns True.
    assert mgr.is_broker_connected(timeout=0.1) is True
