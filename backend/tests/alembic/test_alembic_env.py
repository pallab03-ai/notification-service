"""Tests for ``alembic/env.py``.

The env module is the contract between the application and Alembic.
These tests verify:

* ``target_metadata`` is wired to :attr:`Base.metadata`.
* The naming convention is applied to ``Base.metadata``.
* Both online and offline entry points exist.
* ``compare_type`` / ``compare_server_default`` / ``render_as_batch``
  are passed to ``context.configure`` in both modes.
* The DSN is read from the ``DATABASE_SYNC_URL`` environment
  variable (matches :mod:`app.database.config`).
* The migration history is loaded from ``alembic/versions``.
"""

from __future__ import annotations

import importlib.util
import io
import os
import sys
import types
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_DIR = BACKEND_ROOT / "alembic"
VERSIONS_DIR = ALEMBIC_DIR / "versions"
ENV_FILE = ALEMBIC_DIR / "env.py"
SCRIPT_MAKO = ALEMBIC_DIR / "script.py.mako"
ALEMBIC_INI = BACKEND_ROOT / "alembic.ini"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@contextmanager
def _stub_alembic_context(
    offline: bool = True,
) -> tuple[types.ModuleType, dict[str, object]]:
    """Replace ``alembic.context`` and the parts of ``alembic`` env.py
    depends on with stubs.

    The stub is wired into both ``sys.modules['alembic.context']`` AND
    ``sys.modules['alembic'].context`` so that env.py's
    ``from alembic import context`` and the package's own
    ``from . import context`` both resolve to the same stub.

    For online mode we also stub ``engine_from_config`` and
    ``pool.NullPool`` so the module-level dispatcher does not try to
    reach a real database.

    Returns the stub module and a dict that captures the kwargs passed
    to ``context.configure`` (online or offline).
    """
    captured: dict[str, object] = {}

    def _configure(**kwargs: object) -> None:
        captured.update(kwargs)

    @contextmanager
    def _begin_transaction() -> Iterator[None]:
        yield

    @contextmanager
    def _connect() -> Iterator[MagicMock]:
        yield MagicMock()

    ctx = types.ModuleType("alembic.context")
    ctx.config = MagicMock()
    ctx.config.config_file_name = None
    ctx.config.get_main_option = MagicMock(  # type: ignore[method-assign]
        return_value="postgresql+psycopg2://user:pass@localhost/db"
    )
    ctx.config.get_section = MagicMock(return_value={})  # type: ignore[method-assign]
    ctx.config.set_main_option = MagicMock()  # type: ignore[method-assign]
    ctx.config.config_ini_section = "alembic"
    ctx.is_offline_mode = MagicMock(return_value=offline)  # type: ignore[method-assign]
    ctx.configure = _configure  # type: ignore[attr-defined]
    ctx.begin_transaction = _begin_transaction  # type: ignore[attr-defined]
    ctx.run_migrations = MagicMock()  # type: ignore[method-assign]

    # Stub the `op` module - env.py imports it for the migration operations.
    op_mod = types.ModuleType("alembic.op")
    op_mod.create_table = MagicMock()
    op_mod.create_index = MagicMock()
    op_mod.drop_table = MagicMock()
    op_mod.drop_index = MagicMock()

    # Stub `engine_from_config` so the online path can build a "connectable".
    fake_connectable = MagicMock()
    fake_connectable.connect = _connect  # type: ignore[method-assign]

    def _fake_engine_from_config(
        *_args: object, **_kwargs: object
    ) -> MagicMock:
        return fake_connectable

    engine_mod = types.ModuleType("sqlalchemy.engine_from_config_alias")
    # We'll patch `engine_from_config` directly in the sqlalchemy module
    # that env.py imported it from. Save the original so we can restore.

    # Stub the parent `alembic` package.
    alembic_pkg = types.ModuleType("alembic")
    alembic_pkg.context = ctx  # type: ignore[attr-defined]
    alembic_pkg.op = op_mod  # type: ignore[attr-defined]

    import sqlalchemy as _sa

    original_engine_from_config = _sa.engine_from_config
    _sa.engine_from_config = _fake_engine_from_config  # type: ignore[assignment]
    pool_mod = _sa.pool
    original_null_pool = pool_mod.NullPool
    pool_mod.NullPool = MagicMock()  # type: ignore[assignment]

    original_context = sys.modules.get("alembic.context")
    original_op = sys.modules.get("alembic.op")
    original_pkg = sys.modules.get("alembic")
    sys.modules["alembic"] = alembic_pkg
    sys.modules["alembic.context"] = ctx
    sys.modules["alembic.op"] = op_mod
    try:
        yield ctx, captured
    finally:
        for name, original in (
            ("alembic.context", original_context),
            ("alembic.op", original_op),
            ("alembic", original_pkg),
        ):
            if original is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = original
        _sa.engine_from_config = original_engine_from_config  # type: ignore[assignment]
        pool_mod.NullPool = original_null_pool  # type: ignore[assignment]


def _load_env_module() -> types.ModuleType:
    """Load ``alembic/env.py`` as a fresh module."""
    spec = importlib.util.spec_from_file_location("alembic_env_under_test", ENV_FILE)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# File presence (contract pinned by the module spec)
# ---------------------------------------------------------------------------


def test_alembic_ini_exists() -> None:
    assert ALEMBIC_INI.is_file()


def test_env_file_exists() -> None:
    assert ENV_FILE.is_file()


def test_script_mako_exists() -> None:
    assert SCRIPT_MAKO.is_file()


def test_versions_directory_exists() -> None:
    assert VERSIONS_DIR.is_dir()


def test_initial_migration_exists() -> None:
    assert (VERSIONS_DIR / "0001_initial_schema.py").is_file()


def test_alembic_ini_points_to_script_location() -> None:
    text = ALEMBIC_INI.read_text(encoding="utf-8")
    assert "script_location = alembic" in text


# ---------------------------------------------------------------------------
# target_metadata + naming convention
# ---------------------------------------------------------------------------


def test_target_metadata_is_base_metadata() -> None:
    with _stub_alembic_context(offline=True):
        mod = _load_env_module()
        from app.database import Base

        assert mod.target_metadata is Base.metadata


def test_naming_convention_is_applied() -> None:
    with _stub_alembic_context(offline=True):
        mod = _load_env_module()
        from app.database import Base

        convention = Base.metadata.naming_convention
        assert convention is not None
        # All five constraint kinds must be present.
        for kind in ("ix", "uq", "ck", "fk", "pk"):
            assert kind in convention, f"missing naming convention for {kind}"


def test_naming_convention_uses_deterministic_names() -> None:
    with _stub_alembic_context(offline=True):
        mod = _load_env_module()
        from app.database import Base

        convention = Base.metadata.naming_convention
        # Pin a sample of the templates so a sloppy template change is caught.
        assert convention["pk"] == "pk_%(table_name)s"
        assert convention["fk"] == "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"
        assert convention["uq"] == "uq_%(table_name)s_%(column_0_name)s"


# ---------------------------------------------------------------------------
# Entry points (online + offline)
# ---------------------------------------------------------------------------


def test_offline_entry_point_configures_compare_options() -> None:
    with _stub_alembic_context(offline=True) as (_ctx, captured):
        mod = _load_env_module()
        mod.run_migrations_offline()

    assert captured.get("compare_type") is True
    assert captured.get("compare_server_default") is True
    assert captured.get("render_as_batch") is False
    # Offline mode must NOT require a live connection - target_metadata
    # is sufficient.
    assert "target_metadata" in captured
    # literal_binds is the canonical offline-mode option.
    assert captured.get("literal_binds") is True


def test_online_entry_point_configures_compare_options() -> None:
    with _stub_alembic_context(offline=False) as (_ctx, captured):
        mod = _load_env_module()
        mod.run_migrations_online()

    assert captured.get("compare_type") is True
    assert captured.get("compare_server_default") is True
    assert captured.get("render_as_batch") is False
    assert "connection" in captured
    assert "target_metadata" in captured


def test_offline_mode_dispatches_to_offline_runner() -> None:
    with _stub_alembic_context(offline=True) as (ctx, captured):
        mod = _load_env_module()
        # Re-run the module-level dispatcher with the stubbed context.
        if ctx.is_offline_mode():
            mod.run_migrations_offline()
        else:
            mod.run_migrations_online()

    # Offline mode populates literal_binds; online does not.
    assert captured.get("literal_binds") is True


def test_online_mode_dispatches_to_online_runner() -> None:
    with _stub_alembic_context(offline=False) as (ctx, captured):
        mod = _load_env_module()
        if ctx.is_offline_mode():
            mod.run_migrations_offline()
        else:
            mod.run_migrations_online()

    # Online mode passes a connection; offline does not.
    assert "connection" in captured


# ---------------------------------------------------------------------------
# DSN handling
# ---------------------------------------------------------------------------


def test_database_sync_url_env_var_overrides_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_SYNC_URL", "postgresql+psycopg2://env:env@db/app")
    with _stub_alembic_context(offline=True) as (_ctx, _captured):
        mod = _load_env_module()
        # The module must call set_main_option with the env URL.
        mod.config.set_main_option.assert_any_call(  # type: ignore[attr-defined]
            "sqlalchemy.url", "postgresql+psycopg2://env:env@db/app"
        )


def test_no_env_var_keeps_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_SYNC_URL", raising=False)
    with _stub_alembic_context(offline=True) as (_ctx, _captured):
        mod = _load_env_module()
        # set_main_option must NOT have been called.
        mod.config.set_main_option.assert_not_called()  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# end-to-end: ScriptDirectory + offline SQL generation
# ---------------------------------------------------------------------------


def test_script_directory_finds_initial_migration() -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    script = ScriptDirectory.from_config(cfg)
    revisions = [s.revision for s in script.walk_revisions()]
    assert "0001" in revisions


def test_offline_sql_emits_create_table_for_all_four_tables() -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))

    captured = io.StringIO()
    old_stdout = sys.stdout
    sys.stdout = captured
    try:
        command.upgrade(cfg, "head", sql=True)
    finally:
        sys.stdout = old_stdout
    sql = captured.getvalue()

    for table in ("users", "devices", "notifications", "delivery_logs"):
        assert f"CREATE TABLE {table}" in sql, f"missing CREATE TABLE {table}"


def test_offline_sql_uses_pg_specific_types() -> None:
    """JSONB and TIMESTAMP WITH TIME ZONE prove the PG dialect is used."""
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))

    captured = io.StringIO()
    old_stdout = sys.stdout
    sys.stdout = captured
    try:
        command.upgrade(cfg, "head", sql=True)
    finally:
        sys.stdout = old_stdout
    sql = captured.getvalue()

    assert "JSONB" in sql
    assert "TIMESTAMP WITH TIME ZONE" in sql
    assert "UUID" in sql


def test_offline_sql_uses_naming_convention() -> None:
    """Constraint names from the convention should appear in the SQL."""
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))

    captured = io.StringIO()
    old_stdout = sys.stdout
    sys.stdout = captured
    try:
        command.upgrade(cfg, "head", sql=True)
    finally:
        sys.stdout = old_stdout
    sql = captured.getvalue()

    for name in (
        "pk_users",
        "pk_devices",
        "pk_notifications",
        "pk_delivery_logs",
        "uq_users_email",
        "uq_devices_device_token",
        "fk_devices_user_id_users",
        "fk_notifications_user_id_users",
        "fk_delivery_logs_notification_id_notifications",
        "fk_delivery_logs_device_id_devices",
    ):
        assert name in sql, f"missing constraint {name}"


# ---------------------------------------------------------------------------
# script.py.mako
# ---------------------------------------------------------------------------


def test_script_mako_contains_revision_skeleton() -> None:
    text = SCRIPT_MAKO.read_text(encoding="utf-8")
    for token in (
        "${message}",
        "Revision ID: ${up_revision}",
        "Revises: ${down_revision | comma,n}",
        "def upgrade()",
        "def downgrade()",
        'revision: str = ${repr(up_revision)}',
        "from alembic import op",
        "import sqlalchemy as sa",
    ):
        assert token in text, f"missing token: {token}"
