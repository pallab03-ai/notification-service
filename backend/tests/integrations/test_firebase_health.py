"""Tests for :mod:`app.integrations.firebase_health` — :class:`FirebaseHealth`.

Coverage:

* :class:`FirebaseHealth` — construction (default vs explicit
  client), :attr:`client` property, :meth:`health_check` for
  every reachable state:

  * enabled + uninitialized: ``healthy=False``, ``enabled=True``,
    ``initialized=False``, ``credential_loaded=False``;
  * enabled + initialized: ``healthy=True``, ``enabled=True``,
    ``initialized=True``, ``credential_loaded=True``;
  * disabled: ``healthy=False``, ``enabled=False``,
    ``initialized=False``, ``credential_loaded=False``;
  * SDK version is always present (we always have a client);
* the health-check response is a dict with the documented keys.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import firebase_admin
import pytest

from app.integrations.firebase_client import (
    FirebaseClient,
    set_firebase_client,
)
from app.integrations.firebase_config import FirebaseConfig
from app.integrations.firebase_health import FirebaseHealth

if TYPE_CHECKING:
    from pathlib import Path

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _reset_singleton() -> None:
    """Reset the process-wide :class:`FirebaseClient` singleton between tests."""
    set_firebase_client(None)
    yield
    set_firebase_client(None)


@pytest.fixture
def real_credentials_path(backend_root: Path) -> Path:
    """Path to the dev service-account JSON shipped in ``backend/secret/``."""
    candidates = sorted(
        (backend_root / "secret").glob("push-notification-system-*-firebase-adminsdk-*.json")
    )
    if not candidates:
        pytest.skip("No real Firebase credentials file present")
    return candidates[0]


@pytest.fixture
def unique_app_name() -> str:
    return f"test-firebase-health-{uuid.uuid4().hex[:12]}"


@pytest.fixture
def cleanup_firebase_apps() -> list[str]:
    """Delete every Firebase app we created during the test."""
    created: list[str] = []
    yield created
    for name in created:
        try:
            app = firebase_admin.get_app(name)
            firebase_admin.delete_app(app)
        except ValueError:
            pass


@pytest.fixture
def enabled_config(real_credentials_path: Path, unique_app_name: str) -> FirebaseConfig:
    return FirebaseConfig(
        enabled=True,
        project_id="push-notification-system-6ea71",
        credentials=str(real_credentials_path),
        app_name=unique_app_name,
    )


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


def test_health_uses_singleton_when_no_client() -> None:
    """No explicit client + no singleton → builds a default client."""
    health = FirebaseHealth()
    assert isinstance(health.client, FirebaseClient)


def test_health_uses_explicit_client(enabled_config: FirebaseConfig) -> None:
    client = FirebaseClient(enabled_config)
    health = FirebaseHealth(client=client)
    assert health.client is client


def test_health_client_property(enabled_config: FirebaseConfig) -> None:
    health = FirebaseHealth(client=FirebaseClient(enabled_config))
    assert isinstance(health.client, FirebaseClient)


# ---------------------------------------------------------------------------
# health_check — enabled + uninitialized
# ---------------------------------------------------------------------------


def test_health_check_enabled_uninitialized(enabled_config: FirebaseConfig) -> None:
    client = FirebaseClient(enabled_config)
    health = FirebaseHealth(client=client)
    result = health.health_check()

    assert result["healthy"] is False
    assert result["enabled"] is True
    assert result["initialized"] is False
    assert result["credential_loaded"] is False
    assert result["project_id"] == "push-notification-system-6ea71"
    assert isinstance(result["sdk_version"], str)
    assert result["sdk_version"] != ""


# ---------------------------------------------------------------------------
# health_check — enabled + initialized
# ---------------------------------------------------------------------------


def test_health_check_enabled_initialized(
    enabled_config: FirebaseConfig,
    cleanup_firebase_apps: list[str],
) -> None:
    cleanup_firebase_apps.append(enabled_config.app_name)
    client = FirebaseClient(enabled_config)
    client.initialize()
    health = FirebaseHealth(client=client)
    result = health.health_check()

    assert result["healthy"] is True
    assert result["enabled"] is True
    assert result["initialized"] is True
    assert result["credential_loaded"] is True
    assert result["project_id"] == "push-notification-system-6ea71"
    assert isinstance(result["sdk_version"], str)
    assert result["sdk_version"] != ""


# ---------------------------------------------------------------------------
# health_check — disabled
# ---------------------------------------------------------------------------


def test_health_check_disabled() -> None:
    cfg = FirebaseConfig(
        enabled=False,
        project_id="disabled-proj",
        credentials="/nonexistent.json",
        app_name="[DEFAULT]",
    )
    client = FirebaseClient(cfg)
    health = FirebaseHealth(client=client)
    result = health.health_check()

    assert result["healthy"] is False
    assert result["enabled"] is False
    assert result["initialized"] is False
    assert result["credential_loaded"] is False
    assert result["project_id"] == "disabled-proj"
    assert isinstance(result["sdk_version"], str)


# ---------------------------------------------------------------------------
# health_check — dict shape
# ---------------------------------------------------------------------------


def test_health_check_dict_shape(enabled_config: FirebaseConfig) -> None:
    client = FirebaseClient(enabled_config)
    health = FirebaseHealth(client=client)
    result = health.health_check()

    expected_keys = {
        "healthy",
        "enabled",
        "initialized",
        "credential_loaded",
        "project_id",
        "sdk_version",
    }
    assert expected_keys.issubset(result.keys())


def test_health_check_returns_dict_type(enabled_config: FirebaseConfig) -> None:
    client = FirebaseClient(enabled_config)
    health = FirebaseHealth(client=client)
    result = health.health_check()
    assert isinstance(result, dict)
