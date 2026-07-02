"""Configuration tests for docker-compose.yml."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

REQUIRED_SERVICES = {"backend", "worker", "postgres", "redis"}


@pytest.fixture(scope="module")
def compose(backend_root: Path) -> dict:
    path = backend_root / "docker-compose.yml"
    if not path.is_file():
        pytest.skip("docker-compose.yml not present")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


class TestComposeStructure:
    def test_compose_parses_as_yaml(self, compose: dict) -> None:
        assert isinstance(compose, dict), "docker-compose.yml must parse to a mapping"

    def test_compose_has_version_or_name(self, compose: dict) -> None:
        # Modern Compose ignores `version`, but `name` is required for stack isolation.
        assert "name" in compose, "docker-compose.yml should declare a top-level 'name'"

    def test_compose_declares_required_services(self, compose: dict) -> None:
        services = compose.get("services", {})
        missing = REQUIRED_SERVICES - services.keys()
        assert not missing, f"Missing services: {missing}"

    def test_compose_declares_appnet_network(self, compose: dict) -> None:
        nets = compose.get("networks", {})
        assert "appnet" in nets, "Compose must declare an 'appnet' bridge network"
        assert nets["appnet"].get("driver") == "bridge", "appnet must be a bridge network"

    def test_compose_declares_persistent_volumes(self, compose: dict) -> None:
        vols = compose.get("volumes", {})
        for name in ("postgres_data", "redis_data"):
            assert name in vols, f"Named volume '{name}' must be declared"

    def test_all_services_attach_to_appnet(self, compose: dict) -> None:
        services = compose.get("services", {})
        for name, svc in services.items():
            nets = svc.get("networks", [])
            if isinstance(nets, dict):
                nets = list(nets.keys())
            assert "appnet" in nets, f"Service '{name}' must attach to the appnet network"


class TestServiceHealthchecks:
    @pytest.mark.parametrize("service_name", sorted(REQUIRED_SERVICES))
    def test_service_has_healthcheck(self, compose: dict, service_name: str) -> None:
        svc = compose["services"][service_name]
        assert "healthcheck" in svc, f"Service '{service_name}' must declare a healthcheck"

    @pytest.mark.parametrize("service_name", sorted(REQUIRED_SERVICES))
    def test_service_healthcheck_has_test(self, compose: dict, service_name: str) -> None:
        hc = compose["services"][service_name]["healthcheck"]
        assert "test" in hc, f"Service '{service_name}' healthcheck must define 'test'"


class TestServiceRestartPolicies:
    @pytest.mark.parametrize("service_name", sorted(REQUIRED_SERVICES))
    def test_service_has_restart_policy(self, compose: dict, service_name: str) -> None:
        svc = compose["services"][service_name]
        assert "restart" in svc, f"Service '{service_name}' must declare a restart policy"
        assert svc["restart"] == "unless-stopped", (
            f"Service '{service_name}' restart policy must be 'unless-stopped'"
        )


class TestDependencyOrdering:
    def test_backend_waits_for_dependencies(self, compose: dict) -> None:
        backend = compose["services"]["backend"]
        deps = backend.get("depends_on", {})
        for required in ("postgres", "redis"):
            assert required in deps, f"backend must depend_on {required}"
            assert deps[required].get("condition") == "service_healthy", (
                f"backend depends_on {required} must use condition: service_healthy"
            )

    def test_worker_waits_for_dependencies(self, compose: dict) -> None:
        worker = compose["services"]["worker"]
        deps = worker.get("depends_on", {})
        for required in ("postgres", "redis"):
            assert required in deps, f"worker must depend_on {required}"
            assert deps[required].get("condition") == "service_healthy", (
                f"worker depends_on {required} must use condition: service_healthy"
            )

    def test_backend_does_not_block_worker(self, compose: dict) -> None:
        # The worker must not wait for the API to be healthy — that creates
        # a tight coupling and a chicken-and-egg bootstrap problem.
        worker = compose["services"]["worker"]
        deps = worker.get("depends_on", {})
        assert "backend" not in deps, (
            "worker must not depend_on backend; that would require the API to be healthy "
            "before the worker starts"
        )


class TestServiceImages:
    def test_postgres_uses_postgres_16(self, compose: dict) -> None:
        assert "postgres:16" in compose["services"]["postgres"]["image"]

    def test_redis_uses_redis_7(self, compose: dict) -> None:
        assert "redis:7" in compose["services"]["redis"]["image"]


class TestNoPrematureImplementation:
    """The Docker environment must not bake in assumptions about modules that
    have not been implemented yet. These tests guard the module boundary."""

    def test_no_reference_to_celery_app_module(self, compose: dict) -> None:
        # Module 1.2 is infrastructure only. References to the Celery app
        # belong in the worker module.
        for name, svc in compose["services"].items():
            for key in ("command", "entrypoint"):
                value = svc.get(key, "")
                assert "celery" not in str(value).lower(), (
                    f"Service '{name}' must not reference celery commands "
                    "(placeholder only — wiring is added in a later module)"
                )

    def test_no_reference_to_uvicorn_module(self, compose: dict) -> None:
        for name, svc in compose["services"].items():
            for key in ("command", "entrypoint"):
                value = svc.get(key, "")
                assert "uvicorn" not in str(value).lower(), (
                    f"Service '{name}' must not reference uvicorn commands"
                )
