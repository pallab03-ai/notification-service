"""Tests for :mod:`app.integrations.firebase_config` and :mod:`app.integrations.firebase_client`.

Coverage:

* :class:`FirebaseConfig` — defaults, env-var loading, bounds
  (empty / too-long project ID and credentials path), the
  ``.json``-extension validator, the whitespace-stripping
  validator, the disabled flag, the :attr:`is_disabled` property;
* :class:`FirebaseClient` — construction (default + explicit
  config), the two DI factories (``credentials_factory``,
  ``app_factory``), the cached-state accessors
  (:meth:`is_enabled`, :meth:`is_initialized`,
  :meth:`credential_loaded`, :meth:`sdk_version`),
  :meth:`initialize` against the real Firebase Admin SDK
  (using a unique app name per test so the process-wide
  ``firebase_admin._apps`` dict stays clean), every failure
  path (disabled, missing file, non-JSON, wrong type,
  project-ID mismatch, project-ID missing, app-factory
  raising), :meth:`initialize` idempotency,
  :meth:`get_app` / :meth:`get_messaging` before and after
  init, :meth:`shutdown` (no-op when uninitialized, real
  delete when initialized, swallows SDK delete failures);
* the default factories (``_default_credentials_factory`` and
  ``_default_app_factory``) and their exception-translation
  branches;
* the three typed exceptions — default code, explicit code,
  :meth:`str` and :meth:`repr` shape;
* the lazy singleton + DI seam.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import firebase_admin
import pytest
from firebase_admin import credentials, messaging
from pydantic import ValidationError

from app.integrations.firebase_client import (
    FirebaseClient,
    FirebaseConfigurationException,
    FirebaseCredentialException,
    FirebaseInitializationException,
    _default_app_factory,
    _default_credentials_factory,
    get_firebase_client,
    set_firebase_client,
)
from app.integrations.firebase_config import (
    FIREBASE_CREDENTIALS_MAX_LENGTH,
    FIREBASE_NAME_MAX_LENGTH,
    FirebaseConfig,
)

if TYPE_CHECKING:
    from firebase_admin.credentials import Base as CredentialBase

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
    """A unique Firebase app name per test (so process-wide state stays clean)."""
    return f"test-firebase-{uuid.uuid4().hex[:12]}"


@pytest.fixture
def enabled_config(real_credentials_path: Path, unique_app_name: str) -> FirebaseConfig:
    """An enabled config that points at the real service-account JSON."""
    return FirebaseConfig(
        enabled=True,
        project_id="push-notification-system-6ea71",
        credentials=str(real_credentials_path),
        app_name=unique_app_name,
    )


@pytest.fixture
def disabled_config() -> FirebaseConfig:
    """A disabled config (no init, no credential read)."""
    return FirebaseConfig(
        enabled=False,
        project_id="disabled-project",
        credentials="/nonexistent/disabled.json",
        app_name="[DEFAULT]",
    )


@pytest.fixture
def cleanup_firebase_apps() -> Any:
    """Delete every Firebase app we created during the test."""
    created: list[str] = []
    yield created
    for name in created:
        try:
            app = firebase_admin.get_app(name)
            firebase_admin.delete_app(app)
        except ValueError:
            pass


# ---------------------------------------------------------------------------
# FirebaseConfig — defaults and custom values
# ---------------------------------------------------------------------------


def test_config_defaults_to_enabled_and_default_app_name() -> None:
    cfg = FirebaseConfig(
        project_id="my-project",
        credentials="./creds.json",
    )
    assert cfg.enabled is True
    assert cfg.project_id == "my-project"
    assert cfg.credentials == "./creds.json"
    assert cfg.app_name == "[DEFAULT]"
    assert cfg.is_disabled is False


def test_config_disabled_flag() -> None:
    cfg = FirebaseConfig(
        enabled=False,
        project_id="x",
        credentials="./x.json",
    )
    assert cfg.enabled is False
    assert cfg.is_disabled is True


def test_config_custom_app_name() -> None:
    cfg = FirebaseConfig(
        project_id="p",
        credentials="./c.json",
        app_name="my-custom-app",
    )
    assert cfg.app_name == "my-custom-app"


# ---------------------------------------------------------------------------
# FirebaseConfig — env-var loading
# ---------------------------------------------------------------------------


def test_config_reads_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FIREBASE_ENABLED", "false")
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "env-proj")
    monkeypatch.setenv("FIREBASE_CREDENTIALS", "./env-creds.json")
    monkeypatch.setenv("FIREBASE_APP_NAME", "env-app")
    cfg = FirebaseConfig()
    assert cfg.enabled is False
    assert cfg.project_id == "env-proj"
    assert cfg.credentials == "./env-creds.json"
    assert cfg.app_name == "env-app"


def test_config_env_strips_whitespace(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "  spaced-proj  \n")
    monkeypatch.setenv("FIREBASE_CREDENTIALS", "./creds.json\n")
    cfg = FirebaseConfig()
    assert cfg.project_id == "spaced-proj"
    assert cfg.credentials == "./creds.json"


# ---------------------------------------------------------------------------
# FirebaseConfig — bounds + validation
# ---------------------------------------------------------------------------


def test_config_empty_project_id_raises() -> None:
    with pytest.raises(ValidationError):
        FirebaseConfig(project_id="", credentials="./c.json")


def test_config_empty_credentials_raises() -> None:
    with pytest.raises(ValidationError):
        FirebaseConfig(project_id="p", credentials="")


def test_config_empty_app_name_raises() -> None:
    with pytest.raises(ValidationError):
        FirebaseConfig(project_id="p", credentials="./c.json", app_name="")


def test_config_too_long_project_id_raises() -> None:
    with pytest.raises(ValidationError):
        FirebaseConfig(
            project_id="x" * (FIREBASE_NAME_MAX_LENGTH + 1),
            credentials="./c.json",
        )


def test_config_too_long_credentials_path_raises() -> None:
    with pytest.raises(ValidationError):
        FirebaseConfig(
            project_id="p",
            credentials="x" * (FIREBASE_CREDENTIALS_MAX_LENGTH + 1),
        )


def test_config_credentials_must_end_with_json() -> None:
    with pytest.raises(ValidationError):
        FirebaseConfig(project_id="p", credentials="./creds.txt")


def test_config_uppercase_json_extension_accepted() -> None:
    cfg = FirebaseConfig(project_id="p", credentials="./creds.JSON")
    assert cfg.credentials == "./creds.JSON"


# ---------------------------------------------------------------------------
# FirebaseClient — construction
# ---------------------------------------------------------------------------


def test_client_default_uses_module_config(
    monkeypatch: pytest.MonkeyPatch,
    real_credentials_path: Path,
) -> None:
    monkeypatch.setenv("FIREBASE_ENABLED", "true")
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "push-notification-system-6ea71")
    monkeypatch.setenv("FIREBASE_CREDENTIALS", str(real_credentials_path))
    client = FirebaseClient()
    assert client.is_enabled() is True
    assert client.is_initialized() is False
    assert client.credential_loaded() is False
    assert isinstance(client.sdk_version, str)
    assert client.sdk_version != ""
    assert client.config.project_id == "push-notification-system-6ea71"


def test_client_explicit_config(enabled_config: FirebaseConfig) -> None:
    client = FirebaseClient(enabled_config)
    assert client.config is enabled_config
    assert client.is_enabled() is True


def test_client_di_credentials_factory_not_called_yet(
    enabled_config: FirebaseConfig,
) -> None:
    """The DI factories must not be called until ``initialize()`` runs."""
    factory = MagicMock()
    client = FirebaseClient(enabled_config, credentials_factory=factory)
    assert client.is_initialized() is False
    factory.assert_not_called()


def test_client_di_app_factory_not_called_yet(enabled_config: FirebaseConfig) -> None:
    factory = MagicMock()
    client = FirebaseClient(enabled_config, app_factory=factory)
    assert client.is_initialized() is False
    factory.assert_not_called()


# ---------------------------------------------------------------------------
# FirebaseClient — disabled mode
# ---------------------------------------------------------------------------


def test_client_disabled_initialize_raises(disabled_config: FirebaseConfig) -> None:
    client = FirebaseClient(disabled_config)
    with pytest.raises(FirebaseInitializationException) as exc_info:
        client.initialize()
    assert exc_info.value.code == "disabled"
    assert client.is_initialized() is False
    assert client.credential_loaded() is False


def test_client_disabled_get_app_raises(disabled_config: FirebaseConfig) -> None:
    client = FirebaseClient(disabled_config)
    with pytest.raises(FirebaseInitializationException) as exc_info:
        client.get_app()
    assert exc_info.value.code == "not_initialized"


def test_client_disabled_get_messaging_raises(disabled_config: FirebaseConfig) -> None:
    client = FirebaseClient(disabled_config)
    with pytest.raises(FirebaseInitializationException) as exc_info:
        client.get_messaging()
    assert exc_info.value.code == "not_initialized"


def test_client_disabled_shutdown_is_noop(disabled_config: FirebaseConfig) -> None:
    client = FirebaseClient(disabled_config)
    client.shutdown()  # must not raise
    assert client.is_initialized() is False


# ---------------------------------------------------------------------------
# FirebaseClient — initialize (real SDK, unique app name)
# ---------------------------------------------------------------------------


def test_client_initialize_succeeds(
    enabled_config: FirebaseConfig,
    cleanup_firebase_apps: list[str],
) -> None:
    cleanup_firebase_apps.append(enabled_config.app_name)
    client = FirebaseClient(enabled_config)
    app = client.initialize()
    assert app is not None
    assert app.name == enabled_config.app_name
    assert app.project_id == "push-notification-system-6ea71"
    assert client.is_initialized() is True
    assert client.credential_loaded() is True
    assert client.get_app() is app


def test_client_initialize_is_idempotent(
    enabled_config: FirebaseConfig,
    cleanup_firebase_apps: list[str],
) -> None:
    """A second ``initialize()`` call must return the same cached app."""
    cleanup_firebase_apps.append(enabled_config.app_name)
    client = FirebaseClient(enabled_config)
    first = client.initialize()
    second = client.initialize()
    assert first is second
    assert client.is_initialized() is True


def test_client_initialize_reuses_existing_sdk_app(
    enabled_config: FirebaseConfig,
    cleanup_firebase_apps: list[str],
) -> None:
    """If the SDK already has the app (e.g. via a pre-init fixture), reuse it."""
    cleanup_firebase_apps.append(enabled_config.app_name)
    # Pre-create the app via the SDK directly, bypassing the client.
    pre = firebase_admin.initialize_app(
        credentials.Certificate(enabled_config.credentials),
        name=enabled_config.app_name,
    )
    client = FirebaseClient(enabled_config)
    app = client.initialize()
    assert app is pre
    assert client.is_initialized() is True


# ---------------------------------------------------------------------------
# FirebaseClient — initialize failure paths
# ---------------------------------------------------------------------------


def test_client_initialize_missing_credentials_file(
    enabled_config: FirebaseConfig,
) -> None:
    cfg = FirebaseConfig(
        enabled=True,
        project_id=enabled_config.project_id,
        credentials="/definitely/does/not/exist.json",
        app_name=enabled_config.app_name,
    )
    client = FirebaseClient(cfg)
    with pytest.raises(FirebaseCredentialException) as exc_info:
        client.initialize()
    assert exc_info.value.code == "credentials_file_missing"
    assert client.is_initialized() is False


def test_client_initialize_invalid_json(
    tmp_path: Path,
    enabled_config: FirebaseConfig,
) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("not a json file at all", encoding="utf-8")
    cfg = FirebaseConfig(
        enabled=True,
        project_id=enabled_config.project_id,
        credentials=str(bad),
        app_name=enabled_config.app_name,
    )
    client = FirebaseClient(cfg)
    with pytest.raises(FirebaseCredentialException) as exc_info:
        client.initialize()
    assert exc_info.value.code == "credentials_invalid_json"
    assert client.is_initialized() is False


def test_client_initialize_wrong_type(
    tmp_path: Path,
    enabled_config: FirebaseConfig,
) -> None:
    bad = tmp_path / "wrong-type.json"
    bad.write_text(json.dumps({"type": "authorized_user"}), encoding="utf-8")
    cfg = FirebaseConfig(
        enabled=True,
        project_id=enabled_config.project_id,
        credentials=str(bad),
        app_name=enabled_config.app_name,
    )
    client = FirebaseClient(cfg)
    with pytest.raises(FirebaseCredentialException) as exc_info:
        client.initialize()
    assert exc_info.value.code == "credentials_wrong_type"
    assert client.is_initialized() is False


def test_client_initialize_project_id_mismatch(
    tmp_path: Path,
    real_credentials_path: Path,
    unique_app_name: str,
) -> None:
    # Copy the real credentials to a tmp file so we don't mutate the original,
    # then point the config at a different project_id.
    new_path = tmp_path / "mismatched.json"
    new_path.write_text(real_credentials_path.read_text(encoding="utf-8"), encoding="utf-8")
    cfg = FirebaseConfig(
        enabled=True,
        project_id="different-project-id",
        credentials=str(new_path),
        app_name=unique_app_name,
    )
    client = FirebaseClient(cfg)
    with pytest.raises(FirebaseConfigurationException) as exc_info:
        client.initialize()
    assert exc_info.value.code == "project_id_mismatch"
    assert client.is_initialized() is False


def test_client_initialize_credentials_factory_can_fail(
    enabled_config: FirebaseConfig,
) -> None:
    def boom(_path: str) -> CredentialBase:
        raise FirebaseCredentialException("boom", code="custom_cred_fail")

    client = FirebaseClient(enabled_config, credentials_factory=boom)
    with pytest.raises(FirebaseCredentialException) as exc_info:
        client.initialize()
    assert exc_info.value.code == "custom_cred_fail"
    assert client.is_initialized() is False


def test_client_initialize_app_factory_can_fail(
    enabled_config: FirebaseConfig,
) -> None:
    def boom(_cred: CredentialBase, *, name: str) -> firebase_admin.App:
        raise FirebaseInitializationException("boom", code="custom_app_fail")

    client = FirebaseClient(enabled_config, app_factory=boom)
    with pytest.raises(FirebaseInitializationException) as exc_info:
        client.initialize()
    assert exc_info.value.code == "custom_app_fail"
    assert client.is_initialized() is False


# ---------------------------------------------------------------------------
# FirebaseClient — get_app / get_messaging
# ---------------------------------------------------------------------------


def test_client_get_messaging_returns_module(
    enabled_config: FirebaseConfig,
    cleanup_firebase_apps: list[str],
) -> None:
    cleanup_firebase_apps.append(enabled_config.app_name)
    client = FirebaseClient(enabled_config)
    client.initialize()
    m = client.get_messaging()
    # The SDK exposes messaging as a module; the canonical
    # way to verify is to import the same module here.
    assert m is messaging


# ---------------------------------------------------------------------------
# FirebaseClient — shutdown
# ---------------------------------------------------------------------------


def test_client_shutdown_uninitialized_is_noop(enabled_config: FirebaseConfig) -> None:
    client = FirebaseClient(enabled_config)
    assert client.is_initialized() is False
    client.shutdown()  # must not raise
    assert client.is_initialized() is False
    assert client.credential_loaded() is False


def test_client_shutdown_initialized_clears_state(
    enabled_config: FirebaseConfig,
    cleanup_firebase_apps: list[str],
) -> None:
    cleanup_firebase_apps.append(enabled_config.app_name)
    client = FirebaseClient(enabled_config)
    client.initialize()
    assert client.is_initialized() is True
    client.shutdown()
    assert client.is_initialized() is False
    assert client.credential_loaded() is False
    with pytest.raises(ValueError, match="does not exist"):
        firebase_admin.get_app(enabled_config.app_name)


def test_client_can_reinit_after_shutdown(
    enabled_config: FirebaseConfig,
    cleanup_firebase_apps: list[str],
) -> None:
    cleanup_firebase_apps.append(enabled_config.app_name)
    client = FirebaseClient(enabled_config)
    first = client.initialize()
    client.shutdown()
    second = client.initialize()
    assert second is not None
    assert second.name == enabled_config.app_name
    # The two apps share a name but are distinct objects
    # (the first was deleted; the second is a fresh init).
    assert second is not first


# ---------------------------------------------------------------------------
# Typed exceptions
# ---------------------------------------------------------------------------


def test_firebase_configuration_exception_default_code() -> None:
    exc = FirebaseConfigurationException("bad")
    assert exc.message == "bad"
    assert exc.code == "FirebaseConfigurationException"
    assert str(exc) == "bad"


def test_firebase_configuration_exception_explicit_code() -> None:
    exc = FirebaseConfigurationException("bad", code="project_id_mismatch")
    assert exc.code == "project_id_mismatch"


def test_firebase_configuration_exception_repr() -> None:
    exc = FirebaseConfigurationException("oops", code="c")
    r = repr(exc)
    assert "c" in r
    assert "oops" in r


def test_firebase_initialization_exception_default_code() -> None:
    exc = FirebaseInitializationException("init fail")
    assert exc.message == "init fail"
    assert exc.code == "FirebaseInitializationException"
    assert str(exc) == "init fail"


def test_firebase_initialization_exception_repr() -> None:
    exc = FirebaseInitializationException("boom", code="custom")
    r = repr(exc)
    assert "custom" in r
    assert "boom" in r


def test_firebase_credential_exception_default_code() -> None:
    exc = FirebaseCredentialException("cred fail")
    assert exc.message == "cred fail"
    assert exc.code == "FirebaseCredentialException"
    assert str(exc) == "cred fail"


def test_firebase_credential_exception_explicit_code() -> None:
    exc = FirebaseCredentialException("x", code="custom_cred")
    assert exc.code == "custom_cred"


def test_firebase_credential_exception_is_exception() -> None:
    exc = FirebaseCredentialException("x", code="y")
    assert isinstance(exc, Exception)


# ---------------------------------------------------------------------------
# Lazy singleton + DI seam
# ---------------------------------------------------------------------------


def test_get_firebase_client_returns_singleton(enabled_config: FirebaseConfig) -> None:
    set_firebase_client(FirebaseClient(enabled_config))
    a = get_firebase_client()
    b = get_firebase_client()
    assert a is b


def test_set_firebase_client_overrides_then_resets(enabled_config: FirebaseConfig) -> None:
    set_firebase_client(FirebaseClient(enabled_config))
    first = get_firebase_client()
    custom = FirebaseClient(enabled_config)
    set_firebase_client(custom)
    assert get_firebase_client() is custom
    set_firebase_client(None)
    # After reset, the next call builds a fresh client —
    # which may not be ``first`` because the config could
    # be the same but the object identity is new.
    new = get_firebase_client()
    assert new is not first
    assert new is not custom


# ---------------------------------------------------------------------------
# Bounds constants are public
# ---------------------------------------------------------------------------


def test_bounds_constants_public() -> None:
    assert FIREBASE_NAME_MAX_LENGTH > 0
    assert FIREBASE_CREDENTIALS_MAX_LENGTH > 0


# ---------------------------------------------------------------------------
# Default factories (private helpers, called directly to exercise branches)
# ---------------------------------------------------------------------------


def test_default_credentials_factory_file_not_found() -> None:
    with pytest.raises(FirebaseCredentialException) as exc_info:
        _default_credentials_factory("/nonexistent/firebase-creds.json")
    assert exc_info.value.code == "credentials_file_missing"


def test_default_credentials_factory_invalid_json(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("not a json file", encoding="utf-8")
    with pytest.raises(FirebaseCredentialException) as exc_info:
        _default_credentials_factory(str(bad))
    assert exc_info.value.code == "credentials_invalid"


def test_default_credentials_factory_wrong_service_account_type(
    tmp_path: Path,
) -> None:
    """A JSON file with the wrong ``type`` field triggers the SDK's ValueError."""
    bad = tmp_path / "wrong-type.json"
    bad.write_text(json.dumps({"type": "authorized_user"}), encoding="utf-8")
    with pytest.raises(FirebaseCredentialException) as exc_info:
        _default_credentials_factory(str(bad))
    assert exc_info.value.code == "credentials_invalid"


def test_default_app_factory_value_error_on_duplicate_name(
    real_credentials_path: Path,
    cleanup_firebase_apps: list[str],
) -> None:
    """Calling the default factory twice with the same name raises ValueError → typed."""
    name = f"test-firebase-dup-{uuid.uuid4().hex[:8]}"
    cleanup_firebase_apps.append(name)
    cred = credentials.Certificate(str(real_credentials_path))
    _default_app_factory(cred, name=name)  # first call: succeeds
    with pytest.raises(FirebaseInitializationException) as exc_info:
        _default_app_factory(cred, name=name)
    assert exc_info.value.code == "initialization_failed"


# ---------------------------------------------------------------------------
# Shutdown — swallow SDK errors
# ---------------------------------------------------------------------------


def test_shutdown_swallows_delete_app_exception(
    enabled_config: FirebaseConfig,
    cleanup_firebase_apps: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failure in ``delete_app`` is logged and swallowed."""
    cleanup_firebase_apps.append(enabled_config.app_name)
    client = FirebaseClient(enabled_config)
    client.initialize()

    def _boom(_app: Any) -> None:
        raise RuntimeError("delete failed")

    monkeypatch.setattr(firebase_admin, "delete_app", _boom)
    # Must not raise; state is cleared regardless.
    client.shutdown()
    assert client.is_initialized() is False
    assert client.credential_loaded() is False


# ---------------------------------------------------------------------------
# Pre-flight OSError branch
# ---------------------------------------------------------------------------


def test_client_initialize_unreadable_credentials_file(
    enabled_config: FirebaseConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A file that exists but cannot be read surfaces as ``credentials_unreadable``."""
    cfg = FirebaseConfig(
        enabled=True,
        project_id=enabled_config.project_id,
        credentials=enabled_config.credentials,
        app_name=enabled_config.app_name,
    )
    client = FirebaseClient(cfg)

    def _raise_oserror(*args: Any, **kwargs: Any) -> str:
        raise OSError("read blocked")

    monkeypatch.setattr(Path, "read_text", _raise_oserror)
    with pytest.raises(FirebaseCredentialException) as exc_info:
        client.initialize()
    assert exc_info.value.code == "credentials_unreadable"


# ---------------------------------------------------------------------------
# Config strip-validator — non-string values are returned as-is
# ---------------------------------------------------------------------------


def test_config_strip_validator_returns_non_string_unchanged() -> None:
    # Pydantic-settings always supplies a string for the
    # env vars we care about, but the validator must be
    # robust if a caller passes a non-string (the field
    # type stays ``str`` so the second-stage coercion still
    # raises).
    validator = FirebaseConfig._strip_whitespace
    assert validator(123) == 123  # type: ignore[arg-type]
    assert validator(None) is None  # type: ignore[arg-type]
