"""File-structure tests for the Docker environment module (Module 1.2)."""

from __future__ import annotations

from pathlib import Path


REQUIRED_FILES: tuple[tuple[str, Path], ...] = (
    ("Dockerfile", Path("Dockerfile")),
    ("docker-compose.yml", Path("docker-compose.yml")),
    (".dockerignore", Path(".dockerignore")),
    ("docker/postgres/init.sql", Path("docker/postgres/init.sql")),
    ("docker/redis/redis.conf", Path("docker/redis/redis.conf")),
    ("docker/scripts/start.sh", Path("docker/scripts/start.sh")),
    ("docker/scripts/wait-for-db.sh", Path("docker/scripts/wait-for-db.sh")),
    ("docker/scripts/wait-for-redis.sh", Path("docker/scripts/wait-for-redis.sh")),
)


class TestFilePresence:
    def test_dockerfile_exists(self, dockerfile_path: Path) -> None:
        assert dockerfile_path.is_file(), f"Missing file: {dockerfile_path}"

    def test_compose_exists(self, compose_path: Path) -> None:
        assert compose_path.is_file(), f"Missing file: {compose_path}"

    def test_dockerignore_exists(self, dockerignore_path: Path) -> None:
        assert dockerignore_path.is_file(), f"Missing file: {dockerignore_path}"

    def test_postgres_init_exists(self, postgres_init_path: Path) -> None:
        assert postgres_init_path.is_file(), f"Missing file: {postgres_init_path}"

    def test_redis_conf_exists(self, redis_conf_path: Path) -> None:
        assert redis_conf_path.is_file(), f"Missing file: {redis_conf_path}"

    def test_start_script_exists(self, start_script_path: Path) -> None:
        assert start_script_path.is_file(), f"Missing file: {start_script_path}"

    def test_wait_db_script_exists(self, wait_db_script_path: Path) -> None:
        assert wait_db_script_path.is_file(), f"Missing file: {wait_db_script_path}"

    def test_wait_redis_script_exists(self, wait_redis_script_path: Path) -> None:
        assert wait_redis_script_path.is_file(), f"Missing file: {wait_redis_script_path}"


class TestDirectoryLayout:
    def test_docker_root_directory_present(self, docker_dir: Path) -> None:
        assert docker_dir.is_dir(), f"Missing directory: {docker_dir}"

    def test_postgres_subdirectory_present(self, postgres_dir: Path) -> None:
        assert postgres_dir.is_dir(), f"Missing directory: {postgres_dir}"

    def test_redis_subdirectory_present(self, redis_dir: Path) -> None:
        assert redis_dir.is_dir(), f"Missing directory: {redis_dir}"

    def test_scripts_subdirectory_present(self, scripts_dir: Path) -> None:
        assert scripts_dir.is_dir(), f"Missing directory: {scripts_dir}"


class TestRequiredFileCatalogue:
    def test_every_required_file_exists(self, backend_root: Path) -> None:
        missing: list[str] = [
            label for label, rel in REQUIRED_FILES if not (backend_root / rel).is_file()
        ]
        assert not missing, "Missing required Docker files: " + ", ".join(missing)

    def test_no_unexpected_files_under_docker(self, docker_dir: Path) -> None:
        allowed = {"postgres", "redis", "scripts"}
        actual = {p.name for p in docker_dir.iterdir() if p.is_dir()}
        unexpected = actual - allowed
        assert not unexpected, f"Unexpected directories under docker/: {unexpected}"
