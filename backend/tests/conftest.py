"""Shared pytest fixtures for the backend test suite."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
DOCKER_DIR = BACKEND_ROOT / "docker"
SCRIPTS_DIR = DOCKER_DIR / "scripts"
POSTGRES_DIR = DOCKER_DIR / "postgres"
REDIS_DIR = DOCKER_DIR / "redis"


@pytest.fixture(scope="session")
def backend_root() -> Path:
    """Absolute path to the backend project root."""
    return BACKEND_ROOT


@pytest.fixture(scope="session")
def docker_dir() -> Path:
    """Absolute path to the docker/ directory."""
    return DOCKER_DIR


@pytest.fixture(scope="session")
def scripts_dir() -> Path:
    """Absolute path to the docker/scripts/ directory."""
    return SCRIPTS_DIR


@pytest.fixture(scope="session")
def postgres_dir() -> Path:
    """Absolute path to the docker/postgres/ directory."""
    return POSTGRES_DIR


@pytest.fixture(scope="session")
def redis_dir() -> Path:
    """Absolute path to the docker/redis/ directory."""
    return REDIS_DIR


@pytest.fixture(scope="session")
def dockerfile_path(backend_root: Path) -> Path:
    """Absolute path to the top-level Dockerfile."""
    return backend_root / "Dockerfile"


@pytest.fixture(scope="session")
def compose_path(backend_root: Path) -> Path:
    """Absolute path to docker-compose.yml."""
    return backend_root / "docker-compose.yml"


@pytest.fixture(scope="session")
def dockerignore_path(backend_root: Path) -> Path:
    """Absolute path to .dockerignore."""
    return backend_root / ".dockerignore"


@pytest.fixture(scope="session")
def env_example_path(backend_root: Path) -> Path:
    """Absolute path to .env.example."""
    return backend_root / ".env.example"


@pytest.fixture(scope="session")
def start_script_path(scripts_dir: Path) -> Path:
    """Absolute path to docker/scripts/start.sh."""
    return scripts_dir / "start.sh"


@pytest.fixture(scope="session")
def wait_db_script_path(scripts_dir: Path) -> Path:
    """Absolute path to docker/scripts/wait-for-db.sh."""
    return scripts_dir / "wait-for-db.sh"


@pytest.fixture(scope="session")
def wait_redis_script_path(scripts_dir: Path) -> Path:
    """Absolute path to docker/scripts/wait-for-redis.sh."""
    return scripts_dir / "wait-for-redis.sh"


@pytest.fixture(scope="session")
def postgres_init_path(postgres_dir: Path) -> Path:
    """Absolute path to docker/postgres/init.sql."""
    return postgres_dir / "init.sql"


@pytest.fixture(scope="session")
def redis_conf_path(redis_dir: Path) -> Path:
    """Absolute path to docker/redis/redis.conf."""
    return redis_dir / "redis.conf"


@pytest.fixture
def text(path: Path) -> str:
    """Read a text file and return its content. Skips the test if missing."""
    if not path.exists():
        pytest.skip(f"File not found: {path}")
    return path.read_text(encoding="utf-8")


@pytest.fixture
def lines(text: str) -> Iterator[str]:
    """Iterate the lines of a previously loaded text fixture."""
    yield from text.splitlines()
