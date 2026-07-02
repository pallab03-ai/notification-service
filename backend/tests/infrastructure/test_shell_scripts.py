"""Static-analysis tests for the Docker shell scripts."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest


SHELL_SCRIPTS: tuple[Path, ...] = (
    Path("docker/scripts/start.sh"),
    Path("docker/scripts/wait-for-db.sh"),
    Path("docker/scripts/wait-for-redis.sh"),
)


def _resolve(backend_root: Path, rel: Path) -> Path:
    return backend_root / rel


@pytest.fixture(params=[str(p) for p in SHELL_SCRIPTS])
def script_path(request: pytest.FixtureRequest, backend_root: Path) -> Path:
    return _resolve(backend_root, Path(request.param))


class TestShebang:
    def test_starts_with_shebang(self, script_path: Path) -> None:
        first_line = script_path.read_text(encoding="utf-8").splitlines()[0]
        assert first_line.startswith("#!"), f"{script_path.name} must start with a shebang"
        assert "bash" in first_line, f"{script_path.name} shebang should reference bash"

    def test_uses_env_bash(self, script_path: Path) -> None:
        first_line = script_path.read_text(encoding="utf-8").splitlines()[0]
        assert first_line == "#!/usr/bin/env bash", (
            f"{script_path.name} should use '#!/usr/bin/env bash'"
        )


class TestStrictMode:
    def test_sets_euo_pipefail(self, script_path: Path) -> None:
        content = script_path.read_text(encoding="utf-8")
        assert re.search(r"^set\s+-\S+\s+pipefail", content, re.MULTILINE), (
            f"{script_path.name} must run under 'set ... pipefail' (strict mode)"
        )
        for flag in ("e", "u", "o"):
            assert re.search(rf"^set\s+-\S*{flag}\S*\s+pipefail", content, re.MULTILINE), (
                f"{script_path.name} must enable shell option '{flag}' in 'set' line"
            )


class TestNoPlaceholders:
    def test_no_todo_comments(self, script_path: Path) -> None:
        content = script_path.read_text(encoding="utf-8")
        for marker in ("TODO", "FIXME", "XXX"):
            assert marker not in content, (
                f"{script_path.name} must not contain {marker} placeholders"
            )

    def test_no_dummy_echo(self, script_path: Path) -> None:
        content = script_path.read_text(encoding="utf-8")
        assert "echo 'hello world'" not in content.lower()
        assert "echo \"hello world\"" not in content.lower()


def _bash_is_functional() -> bool:
    """Return True only if 'bash -n' can actually be executed (not just a
    non-functional shim that WSL relay exposes on some Windows installs)."""
    path = shutil.which("bash")
    if path is None:
        return False
    try:
        result = subprocess.run(
            ["bash", "-c", "echo ok"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 and "ok" in result.stdout


@pytest.mark.skipif(not _bash_is_functional(), reason="bash shell is not available")
class TestBashSyntax:
    def test_bash_n_succeeds(self, script_path: Path) -> None:
        result = subprocess.run(
            ["bash", "-n", str(script_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, (
            f"bash -n reported a syntax error in {script_path.name}:\n"
            f"{result.stdout}\n{result.stderr}"
        )


class TestWaitForDbScript:
    def test_references_postgres_host_default(self, backend_root: Path) -> None:
        content = (backend_root / "docker/scripts/wait-for-db.sh").read_text(encoding="utf-8")
        assert "POSTGRES_HOST" in content
        assert "POSTGRES_PORT" in content
        assert "POSTGRES_USER" in content
        assert "POSTGRES_DB" in content
        assert "POSTGRES_PASSWORD" in content

    def test_implements_timeout(self, backend_root: Path) -> None:
        content = (backend_root / "docker/scripts/wait-for-db.sh").read_text(encoding="utf-8")
        assert "TIMEOUT" in content
        assert "INTERVAL" in content
        assert "exit 1" in content

    def test_uses_tcp_probe(self, backend_root: Path) -> None:
        content = (backend_root / "docker/scripts/wait-for-db.sh").read_text(encoding="utf-8")
        assert "/dev/tcp/" in content


class TestWaitForRedisScript:
    def test_references_redis_host_default(self, backend_root: Path) -> None:
        content = (backend_root / "docker/scripts/wait-for-redis.sh").read_text(encoding="utf-8")
        assert "REDIS_HOST" in content
        assert "REDIS_PORT" in content

    def test_uses_ping_probe(self, backend_root: Path) -> None:
        content = (backend_root / "docker/scripts/wait-for-redis.sh").read_text(encoding="utf-8")
        assert "PING" in content
        assert "PONG" in content

    def test_implements_timeout(self, backend_root: Path) -> None:
        content = (backend_root / "docker/scripts/wait-for-redis.sh").read_text(encoding="utf-8")
        assert "TIMEOUT" in content
        assert "exit 1" in content


class TestStartScript:
    def test_invokes_db_and_redis_waits(self, backend_root: Path) -> None:
        content = (backend_root / "docker/scripts/start.sh").read_text(encoding="utf-8")
        assert "wait-for-db.sh" in content
        assert "wait-for-redis.sh" in content

    def test_runs_alembic_migrations(self, backend_root: Path) -> None:
        content = (backend_root / "docker/scripts/start.sh").read_text(encoding="utf-8")
        assert "alembic upgrade head" in content

    def test_supports_service_role_switch(self, backend_root: Path) -> None:
        content = (backend_root / "docker/scripts/start.sh").read_text(encoding="utf-8")
        assert "SERVICE_ROLE" in content
        for role in ("api", "worker", "beat"):
            assert role in content, f"start.sh must support SERVICE_ROLE={role}"
