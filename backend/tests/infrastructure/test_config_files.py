"""Configuration tests for .env.example, .dockerignore, redis.conf, and init.sql."""

from __future__ import annotations

import re
from pathlib import Path

import pytest


# -----------------------------------------------------------------------------
# .env.example
# -----------------------------------------------------------------------------

REQUIRED_ENV_KEYS: tuple[str, ...] = (
    "AUTH_SECRET_KEY",
    "AUTH_ALGORITHM",
    "DATABASE_ASYNC_URL",
    "DATABASE_SYNC_URL",
    "REDIS_HOST",
    "REDIS_PORT",
    "CELERY_BROKER_URL",
    "CELERY_RESULT_BACKEND",
    "FIREBASE_ENABLED",
    "FIREBASE_PROJECT_ID",
    "FIREBASE_CREDENTIALS",
)


class TestEnvExample:
    def test_env_example_exists(self, env_example_path: Path) -> None:
        assert env_example_path.is_file()

    def test_env_example_has_no_real_secrets(self, env_example_path: Path) -> None:
        text = env_example_path.read_text(encoding="utf-8")
        for marker in ("AKIA", "BEGIN PRIVATE KEY", "AIzaSy"):
            assert marker not in text, f".env.example must not contain real secrets ({marker})"

    @pytest.mark.parametrize("key", REQUIRED_ENV_KEYS)
    def test_required_key_present(self, env_example_path: Path, key: str) -> None:
        text = env_example_path.read_text(encoding="utf-8")
        assert re.search(rf"^{key}=", text, re.MULTILINE), (
            f".env.example must declare {key}"
        )

    def test_secret_key_is_a_placeholder(self, env_example_path: Path) -> None:
        text = env_example_path.read_text(encoding="utf-8")
        match = re.search(r"^AUTH_SECRET_KEY=(.+)$", text, re.MULTILINE)
        assert match is not None
        assert "change-me" in match.group(1).lower() or "openssl" in match.group(1).lower(), (
            "AUTH_SECRET_KEY in .env.example must be an obvious placeholder"
        )


# -----------------------------------------------------------------------------
# .dockerignore
# -----------------------------------------------------------------------------

class TestDockerignore:
    def test_dockerignore_exists(self, dockerignore_path: Path) -> None:
        assert dockerignore_path.is_file()

    def test_ignores_git(self, dockerignore_path: Path) -> None:
        text = dockerignore_path.read_text(encoding="utf-8")
        assert ".git" in text

    def test_ignores_env(self, dockerignore_path: Path) -> None:
        text = dockerignore_path.read_text(encoding="utf-8")
        assert ".env" in text
        assert ".env.*" in text
        assert "!.env.example" in text, ".env.example should NOT be ignored"

    def test_ignores_python_artifacts(self, dockerignore_path: Path) -> None:
        text = dockerignore_path.read_text(encoding="utf-8")
        for entry in ("__pycache__", "*.py[cod]", ".pytest_cache", ".mypy_cache", ".ruff_cache"):
            assert entry in text, f".dockerignore should ignore {entry}"

    def test_ignores_secret_files(self, dockerignore_path: Path) -> None:
        text = dockerignore_path.read_text(encoding="utf-8")
        for entry in ("secrets", "*.pem", "*.key", "firebase-service-account.json"):
            assert entry in text, f".dockerignore should ignore {entry}"


# -----------------------------------------------------------------------------
# redis.conf
# -----------------------------------------------------------------------------

class TestRedisConfig:
    def test_redis_conf_exists(self, redis_conf_path: Path) -> None:
        assert redis_conf_path.is_file()

    def test_binds_tcp_port(self, redis_conf_path: Path) -> None:
        text = redis_conf_path.read_text(encoding="utf-8")
        assert re.search(r"^port\s+6379", text, re.MULTILINE)

    def test_persistence_enabled(self, redis_conf_path: Path) -> None:
        text = redis_conf_path.read_text(encoding="utf-8")
        assert re.search(r"^save\s+\d+\s+\d+", text, re.MULTILINE), "RDB persistence should be configured"
        assert re.search(r"^appendonly\s+yes", text, re.MULTILINE), "AOF should be enabled"

    def test_data_directory_set(self, redis_conf_path: Path) -> None:
        text = redis_conf_path.read_text(encoding="utf-8")
        assert re.search(r"^dir\s+/data", text, re.MULTILINE)

    def test_memory_policy_set(self, redis_conf_path: Path) -> None:
        text = redis_conf_path.read_text(encoding="utf-8")
        assert re.search(r"^maxmemory\s+\d+(mb|gb|MB|GB)", text, re.MULTILINE)
        assert re.search(r"^maxmemory-policy\s+\S+", text, re.MULTILINE)

    def test_daemonize_disabled(self, redis_conf_path: Path) -> None:
        # Docker expects PID 1 in the foreground; daemonize=no is required.
        text = redis_conf_path.read_text(encoding="utf-8")
        assert re.search(r"^daemonize\s+no", text, re.MULTILINE), (
            "redis.conf must have 'daemonize no' for Docker"
        )


# -----------------------------------------------------------------------------
# init.sql
# -----------------------------------------------------------------------------

class TestPostgresInit:
    def test_init_sql_exists(self, postgres_init_path: Path) -> None:
        assert postgres_init_path.is_file()

    def test_creates_target_database(self, postgres_init_path: Path) -> None:
        text = postgres_init_path.read_text(encoding="utf-8")
        assert "push_notifications" in text, (
            "init.sql must create or connect to the push_notifications database"
        )

    def test_uses_strict_mode(self, postgres_init_path: Path) -> None:
        text = postgres_init_path.read_text(encoding="utf-8")
        assert "ON_ERROR_STOP" in text, "init.sql should set ON_ERROR_STOP on"

    def test_sets_utc_timezone(self, postgres_init_path: Path) -> None:
        text = postgres_init_path.read_text(encoding="utf-8")
        assert "UTC" in text, "init.sql should set the session timezone to UTC"

    def test_enables_pgcrypto(self, postgres_init_path: Path) -> None:
        text = postgres_init_path.read_text(encoding="utf-8")
        assert "pgcrypto" in text, "init.sql should enable the pgcrypto extension"

    def test_no_premature_business_logic(self, postgres_init_path: Path) -> None:
        # No tables, views, functions or data inserts — those belong to later modules.
        text = postgres_init_path.read_text(encoding="utf-8").upper()
        forbidden = ("CREATE TABLE", "INSERT INTO", "CREATE FUNCTION", "CREATE VIEW", "CREATE TRIGGER")
        for keyword in forbidden:
            assert keyword not in text, (
                f"init.sql must not contain '{keyword}' (premature schema definition)"
            )
