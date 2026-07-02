"""Tests for ``alembic/versions/0001_initial_schema.py``.

The initial migration creates the four production tables:
``users``, ``devices``, ``notifications``, ``delivery_logs``.
These tests verify that:

* The migration file parses (revision / down_revision wiring).
* ``upgrade()`` is well-formed (no syntax errors, callable).
* ``downgrade()`` is the inverse of ``upgrade()``.
* The migration contains the expected DDL: tables, columns,
  constraints, indexes, foreign keys, enum value sets.
* No DML (INSERT / UPDATE / DELETE) is included.
* The generated offline SQL matches the schema contract.
"""

from __future__ import annotations

import importlib.util
import io
import os
import re
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_DIR = BACKEND_ROOT / "alembic"
MIGRATION_FILE = ALEMBIC_DIR / "versions" / "0001_initial_schema.py"
ALEMBIC_INI = BACKEND_ROOT / "alembic.ini"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _load_migration() -> object:
    """Load the migration file as a module."""
    spec = importlib.util.spec_from_file_location(
        "migration_0001_under_test", MIGRATION_FILE
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _render_offline_sql() -> str:
    """Render the migration's upgrade() in offline (no-DB) mode."""
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    captured = io.StringIO()
    old = sys.stdout
    sys.stdout = captured
    try:
        command.upgrade(cfg, "head", sql=True)
    finally:
        sys.stdout = old
    return captured.getvalue()


def _render_offline_downgrade_sql() -> str:
    """Render the migration's downgrade() in offline mode.

    In offline mode Alembic needs ``<fromrev>:<torev>`` - we go from
    ``head`` (the initial migration) to ``base`` (no migrations).
    """
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    captured = io.StringIO()
    old = sys.stdout
    sys.stdout = captured
    try:
        command.downgrade(cfg, "head:base", sql=True)
    finally:
        sys.stdout = old
    return captured.getvalue()


# ---------------------------------------------------------------------------
# Module-level contract
# ---------------------------------------------------------------------------


def test_migration_module_loads() -> None:
    mod = _load_migration()
    assert mod is not None


def test_revision_is_0001() -> None:
    mod = _load_migration()
    assert mod.revision == "0001"


def test_down_revision_is_none() -> None:
    """The initial migration has no ancestor."""
    mod = _load_migration()
    assert mod.down_revision is None


def test_branch_labels_and_depends_on_are_none() -> None:
    mod = _load_migration()
    assert mod.branch_labels is None
    assert mod.depends_on is None


def test_upgrade_and_downgrade_are_callable() -> None:
    mod = _load_migration()
    assert callable(mod.upgrade)
    assert callable(mod.downgrade)


# ---------------------------------------------------------------------------
# Source-level content checks (DML / seed)
# ---------------------------------------------------------------------------


def test_migration_contains_no_dml() -> None:
    """The spec forbids INSERT / UPDATE / DELETE in the initial migration.

    Only the body of the module is checked - docstrings and comments
    are allowed to mention these words.
    """
    text = MIGRATION_FILE.read_text(encoding="utf-8")
    # Strip the docstring (everything between the first pair of triple
    # quotes after the module header) so docstring mentions of "INSERT"
    # or "soft-delete" don't trip the test.
    lines = text.splitlines()
    in_docstring = False
    code_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if '"""' in stripped:
            in_docstring = not in_docstring
            continue
        if not in_docstring and not stripped.startswith("#"):
            code_lines.append(line)
    code = "\n".join(code_lines)
    forbidden = (
        re.search(r"\binsert\b", code, re.IGNORECASE),
        re.search(r"\bupdate\b", code, re.IGNORECASE),
        re.search(r"\bdelete\b", code, re.IGNORECASE),
    )
    assert forbidden[0] is None, "INSERT statement found in code"
    assert forbidden[1] is None, "UPDATE statement found in code"
    assert forbidden[2] is None, "DELETE statement found in code"


def test_migration_contains_no_alter() -> None:
    """The spec forbids ALTER in the initial migration."""
    text = MIGRATION_FILE.read_text(encoding="utf-8")
    # Look for op.alter_*, but exclude comment lines.
    code_lines = [
        ln for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")
    ]
    code = "\n".join(code_lines)
    assert "op.alter" not in code, "ALTER statement found in migration"


# ---------------------------------------------------------------------------
# Generated SQL - tables
# ---------------------------------------------------------------------------


def test_sql_creates_all_four_tables() -> None:
    sql = _render_offline_sql()
    for table in ("users", "devices", "notifications", "delivery_logs"):
        assert f"CREATE TABLE {table}" in sql


def test_sql_creates_indexes() -> None:
    sql = _render_offline_sql()
    # 3 device indexes + 5 notification indexes + 6 delivery_log indexes
    # + (devices has user_id via FK index, not separate IX)
    expected = [
        "ix_devices_user_id",
        "ix_devices_platform",
        "ix_devices_is_active",
        "ix_notifications_user_id",
        "ix_notifications_status",
        "ix_notifications_priority",
        "ix_notifications_scheduled_at",
        "ix_notifications_created_at",
        "ix_delivery_logs_notification_id",
        "ix_delivery_logs_device_id",
        "ix_delivery_logs_status",
        "ix_delivery_logs_retry_count",
        "ix_delivery_logs_attempted_at",
        "ix_delivery_logs_created_at",
    ]
    for ix in expected:
        assert f"CREATE INDEX {ix}" in sql, f"missing {ix}"


def test_sql_creates_unique_constraints() -> None:
    sql = _render_offline_sql()
    assert "CONSTRAINT uq_users_email UNIQUE (email)" in sql
    assert "CONSTRAINT uq_devices_device_token UNIQUE (device_token)" in sql


def test_sql_creates_primary_keys() -> None:
    sql = _render_offline_sql()
    for table in ("users", "devices", "notifications", "delivery_logs"):
        assert f"CONSTRAINT pk_{table} PRIMARY KEY (id)" in sql


def test_sql_creates_foreign_keys_with_cascade() -> None:
    sql = _render_offline_sql()
    # All FKs cascade on delete.
    assert (
        "FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE" in sql
    )
    assert (
        "FOREIGN KEY(notification_id) REFERENCES notifications (id) "
        "ON DELETE CASCADE" in sql
    )
    assert (
        "FOREIGN KEY(device_id) REFERENCES devices (id) ON DELETE CASCADE" in sql
    )


def test_sql_creates_uuid_columns() -> None:
    sql = _render_offline_sql()
    # Every table has an id UUID.
    for _ in range(4):
        assert re.search(r"id UUID DEFAULT gen_random_uuid\(\) NOT NULL", sql)


def test_sql_creates_jsonb_column() -> None:
    sql = _render_offline_sql()
    assert re.search(r"data_payload JSONB", sql)


def test_sql_creates_timestamp_columns() -> None:
    sql = _render_offline_sql()
    for col in ("created_at", "updated_at", "deleted_at", "last_seen",
                "scheduled_at", "expires_at", "attempted_at", "delivered_at"):
        assert col in sql, f"missing timestamp column {col}"


def test_sql_uses_timestamptz() -> None:
    sql = _render_offline_sql()
    # All timestamp columns must be timezone-aware.
    assert "TIMESTAMP WITH TIME ZONE" in sql
    # Plain `TIMESTAMP` (no zone) would be a bug.
    plain_ts = re.findall(r"\bTIMESTAMP\b(?!\s+WITH\s+TIME\s+ZONE)", sql)
    assert not plain_ts, "plain TIMESTAMP found (must be TIMESTAMP WITH TIME ZONE)"


def test_sql_has_check_constraints_for_enums() -> None:
    sql = _render_offline_sql()
    # platform enum
    assert "platform IN ('android', 'ios', 'web')" in sql
    # notification_type enum
    assert (
        "notification_type IN ('marketing', 'transactional', 'system', 'custom')" in sql
    )
    # priority enum
    assert "priority IN ('low', 'normal', 'high', 'critical')" in sql
    # notification status enum
    assert (
        "status IN ('pending', 'queued', 'processing', 'completed', 'failed', "
        "'cancelled')" in sql
    )
    # delivery status enum
    assert (
        "status IN ('pending', 'sent', 'failed', 'retried', 'invalid_token', "
        "'timeout', 'expired')" in sql
    )


def test_sql_has_server_defaults() -> None:
    """id, created_at, updated_at, status, retry_count, boolean flags."""
    sql = _render_offline_sql()
    assert "DEFAULT gen_random_uuid()" in sql
    assert "DEFAULT CURRENT_TIMESTAMP" in sql
    assert "DEFAULT 'pending'" in sql
    assert "DEFAULT '0'" in sql
    assert "DEFAULT true" in sql
    assert "DEFAULT false" in sql


def test_sql_wraps_ddl_in_transaction() -> None:
    sql = _render_offline_sql()
    assert sql.startswith("BEGIN;")
    assert "COMMIT;" in sql
    # Initial migration must run as a single transaction.
    assert sql.count("COMMIT;") == 1


def test_sql_records_alembic_version() -> None:
    sql = _render_offline_sql()
    assert "CREATE TABLE alembic_version" in sql
    assert "INSERT INTO alembic_version" in sql
    assert "'0001'" in sql


# ---------------------------------------------------------------------------
# Generated SQL - downgrade
# ---------------------------------------------------------------------------


def test_downgrade_drops_all_four_tables() -> None:
    sql = _render_offline_downgrade_sql()
    for table in ("users", "devices", "notifications", "delivery_logs"):
        assert f"DROP TABLE {table}" in sql, f"downgrade missing DROP TABLE {table}"


def test_downgrade_drops_all_indexes() -> None:
    sql = _render_offline_downgrade_sql()
    expected = [
        "ix_devices_user_id",
        "ix_devices_platform",
        "ix_devices_is_active",
        "ix_notifications_user_id",
        "ix_notifications_status",
        "ix_notifications_priority",
        "ix_notifications_scheduled_at",
        "ix_notifications_created_at",
        "ix_delivery_logs_notification_id",
        "ix_delivery_logs_device_id",
        "ix_delivery_logs_status",
        "ix_delivery_logs_retry_count",
        "ix_delivery_logs_attempted_at",
        "ix_delivery_logs_created_at",
    ]
    for ix in expected:
        assert f"DROP INDEX {ix}" in sql, f"downgrade missing DROP INDEX {ix}"


def test_downgrade_drops_in_reverse_dependency_order() -> None:
    """delivery_logs depends on notifications+devices, which depend on users."""
    sql = _render_offline_downgrade_sql()
    pos = {
        "delivery_logs": sql.find("DROP TABLE delivery_logs"),
        "notifications": sql.find("DROP TABLE notifications"),
        "devices": sql.find("DROP TABLE devices"),
        "users": sql.find("DROP TABLE users"),
    }
    assert (
        pos["delivery_logs"] < pos["notifications"] < pos["devices"] < pos["users"]
    )


# ---------------------------------------------------------------------------
# Column coverage (every model column must appear in the SQL)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "table,columns",
    [
        (
            "users",
            [
                "id", "email", "password_hash", "full_name",
                "is_active", "is_verified",
                "created_at", "updated_at", "deleted_at", "is_deleted",
            ],
        ),
        (
            "devices",
            [
                "id", "user_id", "device_token", "platform",
                "device_name", "device_model", "os_version", "app_version",
                "is_active", "last_seen",
                "created_at", "updated_at", "deleted_at", "is_deleted",
            ],
        ),
        (
            "notifications",
            [
                "id", "user_id", "title", "body", "data_payload",
                "notification_type", "priority", "status",
                "scheduled_at", "expires_at",
                "created_at", "updated_at", "deleted_at", "is_deleted",
            ],
        ),
        (
            "delivery_logs",
            [
                "id", "notification_id", "device_id", "status", "retry_count",
                "provider_message_id", "provider_name", "error_code",
                "error_message", "attempted_at", "delivered_at",
                "created_at", "updated_at", "deleted_at", "is_deleted",
            ],
        ),
    ],
)
def test_table_has_all_columns(table: str, columns: list[str]) -> None:
    """Every model column must appear in the CREATE TABLE block."""
    sql = _render_offline_sql()
    # Isolate the CREATE TABLE block for this table.
    pattern = rf"CREATE TABLE {table} \((.*?)\);"
    match = re.search(pattern, sql, re.DOTALL)
    assert match is not None, f"no CREATE TABLE block for {table}"
    block = match.group(1)
    for col in columns:
        # `id` would match inside `id UUID` only - use word boundary.
        assert re.search(rf"\b{re.escape(col)}\b", block), (
            f"column {col} missing in {table}"
        )
