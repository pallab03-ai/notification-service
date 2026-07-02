"""Static-analysis tests for the top-level Dockerfile."""

from __future__ import annotations

import re
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def dockerfile_text(dockerfile_path: Path) -> str:
    return dockerfile_path.read_text(encoding="utf-8")


class TestDockerfileBasics:
    def test_uses_syntax_directive(self, dockerfile_text: str) -> None:
        assert dockerfile_text.startswith("# syntax="), (
            "Dockerfile should declare a syntax directive"
        )

    def test_uses_python_3_12(self, dockerfile_text: str) -> None:
        assert "python:3.12" in dockerfile_text, (
            "Dockerfile must use the Python 3.12 image"
        )

    def test_uses_slim_variant(self, dockerfile_text: str) -> None:
        assert "slim" in dockerfile_text, (
            "Dockerfile should use a slim base image"
        )

    def test_does_not_pin_minor_version(self, dockerfile_text: str) -> None:
        assert re.search(r"python:3\.12\.\d+", dockerfile_text) is None, (
            "Base image should track a moving tag (python:3.12-slim-bookworm) "
            "to avoid breaking on upstream patch updates"
        )


class TestDockerfileMultiStage:
    def test_has_builder_stage(self, dockerfile_text: str) -> None:
        assert re.search(r"^FROM\s+\S+\s+AS\s+builder", dockerfile_text, re.MULTILINE), (
            "Dockerfile must define a 'builder' stage"
        )

    def test_has_runtime_stage(self, dockerfile_text: str) -> None:
        assert re.search(r"^FROM\s+\S+\s+AS\s+runtime", dockerfile_text, re.MULTILINE), (
            "Dockerfile must define a 'runtime' stage"
        )

    def test_runtime_copies_dependencies_from_builder(self, dockerfile_text: str) -> None:
        assert re.search(r"COPY\s+--from=builder", dockerfile_text), (
            "Runtime stage must copy artefacts from the builder stage"
        )

    def test_requirements_copied_before_install(self, dockerfile_text: str) -> None:
        requirements_pos = dockerfile_text.find("COPY requirements.txt")
        pip_pos = dockerfile_text.find("pip install")
        assert requirements_pos != -1, "Dockerfile should COPY requirements.txt"
        assert pip_pos != -1, "Dockerfile should run pip install"
        assert requirements_pos < pip_pos, (
            "requirements.txt must be copied before pip install (layer caching)"
        )


class TestDockerfileSecurity:
    def test_does_not_run_as_root_at_end(self, dockerfile_text: str) -> None:
        user_directives = re.findall(r"^USER\s+(.+)$", dockerfile_text, re.MULTILINE)
        assert user_directives, "Dockerfile must end with a USER directive"
        assert user_directives[-1] != "root", "Dockerfile must not end running as root"

    def test_creates_non_root_user(self, dockerfile_text: str) -> None:
        assert "useradd" in dockerfile_text, "Dockerfile should create a non-root user"
        assert "groupadd" in dockerfile_text, "Dockerfile should create a non-root group"

    def test_sets_pip_root_user_action(self, dockerfile_text: str) -> None:
        assert "PIP_ROOT_USER_ACTION=ignore" in dockerfile_text, (
            "Dockerfile should set PIP_ROOT_USER_ACTION=ignore to fail builds as root"
        )


class TestDockerfileRuntimeQuality:
    def test_sets_utf8_locale(self, dockerfile_text: str) -> None:
        assert "LANG=C.UTF-8" in dockerfile_text, "Dockerfile must configure UTF-8 locale"
        assert "LC_ALL=C.UTF-8" in dockerfile_text, "Dockerfile must set LC_ALL"

    def test_sets_timezone(self, dockerfile_text: str) -> None:
        assert "tzdata" in dockerfile_text, "Dockerfile should install tzdata"
        assert "/etc/localtime" in dockerfile_text, (
            "Dockerfile should symlink the local timezone"
        )
        assert re.search(r"^[^#\n]*\bTZ=\S+", dockerfile_text, re.MULTILINE), (
            "Dockerfile should set the TZ env var"
        )

    def test_uses_tini_for_signal_handling(self, dockerfile_text: str) -> None:
        assert "tini" in dockerfile_text, (
            "Dockerfile must install tini for proper PID 1 signal handling"
        )
        assert re.search(r'ENTRYPOINT\s+\[[^]]*tini', dockerfile_text), (
            "ENTRYPOINT should invoke tini"
        )

    def test_declares_healthcheck(self, dockerfile_text: str) -> None:
        assert re.search(r"^HEALTHCHECK", dockerfile_text, re.MULTILINE), (
            "Dockerfile must declare a HEALTHCHECK"
        )

    def test_exposes_port_8000(self, dockerfile_text: str) -> None:
        assert re.search(r"^EXPOSE\s+8000", dockerfile_text, re.MULTILINE), (
            "Dockerfile should EXPOSE port 8000"
        )

    def test_avoids_pip_cache(self, dockerfile_text: str) -> None:
        assert "PIP_NO_CACHE_DIR=1" in dockerfile_text, (
            "Dockerfile should disable pip cache"
        )

    def test_sets_python_unbuffered(self, dockerfile_text: str) -> None:
        assert "PYTHONUNBUFFERED=1" in dockerfile_text, (
            "Dockerfile must set PYTHONUNBUFFERED=1"
        )
