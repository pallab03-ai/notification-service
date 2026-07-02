"""Firebase Admin SDK client and process-wide singleton."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import firebase_admin
from firebase_admin import credentials as _credentials
from firebase_admin import messaging as _messaging
from firebase_admin.credentials import Base as _CredentialBase

from app.integrations.firebase_config import FirebaseConfig

logger = logging.getLogger(__name__)


class FirebaseConfigurationException(Exception):  # noqa: N818
    """Firebase configuration is invalid (missing fields, bad app name, etc.)."""

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.__class__.__name__

    def __str__(self) -> str:
        return self.message

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(code={self.code!r}, message={self.message!r})"


class FirebaseInitializationException(Exception):  # noqa: N818
    """Firebase Admin SDK failed to initialize (network, auth, SDK error)."""

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.__class__.__name__

    def __str__(self) -> str:
        return self.message

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(code={self.code!r}, message={self.message!r})"


class FirebaseCredentialException(Exception):  # noqa: N818
    """The Firebase service-account file is missing, invalid, or wrong type."""

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.__class__.__name__

    def __str__(self) -> str:
        return self.message

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(code={self.code!r}, message={self.message!r})"


def _default_credentials_factory(path: str) -> _CredentialBase:
   
    try:
        return _credentials.Certificate(path)
    except FileNotFoundError as exc:
        raise FirebaseCredentialException(
            f"Firebase credentials file not found: {path}", code="credentials_file_missing"
        ) from exc
    except (ValueError, OSError) as exc:
        
        raise FirebaseCredentialException(
            f"Failed to load Firebase credentials from {path}: {exc}", code="credentials_invalid"
        ) from exc


def _default_app_factory(cred: _CredentialBase, *, name: str) -> firebase_admin.App:
   
    try:
        return firebase_admin.initialize_app(cred, name=name)
    except ValueError as exc:
        raise FirebaseInitializationException(
            f"Failed to initialize Firebase app {name!r}: {exc}", code="initialization_failed"
        ) from exc



CredentialsFactory = Callable[[str], _CredentialBase]

AppFactory = Callable[[_CredentialBase, str], firebase_admin.App]


class FirebaseClient:
    

    def __init__(
        self,
        config: FirebaseConfig | None = None,
        *,
        credentials_factory: CredentialsFactory | None = None,
        app_factory: AppFactory | None = None,
    ) -> None:
        self._config = config or FirebaseConfig()
        self._credentials_factory: CredentialsFactory = (
            credentials_factory if credentials_factory is not None else _default_credentials_factory
        )
        self._app_factory: AppFactory = (
            app_factory if app_factory is not None else _default_app_factory
        )
        self._app: firebase_admin.App | None = None
        self._credential_loaded = False

    @property
    def config(self) -> FirebaseConfig:
       
        return self._config

    @property
    def sdk_version(self) -> str:
     
        return str(firebase_admin.__version__)

    def is_enabled(self) -> bool:
       
        return self._config.enabled

    def is_initialized(self) -> bool:
       
        return self._app is not None

    def credential_loaded(self) -> bool:
       
        return self._credential_loaded

    def initialize(self) -> firebase_admin.App:
        
        if self._app is not None:
            return self._app

        if not self._config.enabled:
            raise FirebaseInitializationException(
                "Firebase is disabled (FIREBASE_ENABLED=false)", code="disabled"
            )

        path = Path(self._config.credentials)
        if not path.is_file():
            raise FirebaseCredentialException(
                f"Firebase credentials file not found: {self._config.credentials}",
                code="credentials_file_missing",
            )

        # Pre-flight parse so the operator sees a typed error before the SDK's generic ValueError.
        try:
            parsed = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise FirebaseCredentialException(
                f"Firebase credentials file is not valid JSON: {exc}", code="credentials_invalid_json"
            ) from exc
        except OSError as exc:
            raise FirebaseCredentialException(
                f"Failed to read Firebase credentials file {path}: {exc}", code="credentials_unreadable"
            ) from exc
        if not isinstance(parsed, dict) or parsed.get("type") != "service_account":
            raise FirebaseCredentialException(
                "Firebase credentials JSON must be a service-account file with type='service_account'",
                code="credentials_wrong_type",
            )

        cert_project = parsed.get("project_id")
        if cert_project and cert_project != self._config.project_id:
            raise FirebaseConfigurationException(
                f"FIREBASE_PROJECT_ID ({self._config.project_id!r}) does not match "
                f"the project_id in the credentials file ({cert_project!r})",
                code="project_id_mismatch",
            )

        cred = self._credentials_factory(self._config.credentials)
        self._credential_loaded = True

        # Reuse an existing process-wide app under the same name (e.g. from a prior test).
        try:
            self._app = firebase_admin.get_app(self._config.app_name)
        except ValueError:
            self._app = None
        if self._app is not None:
            return self._app

        self._app = self._app_factory(cred, name=self._config.app_name)
        return self._app

    def shutdown(self) -> None:
        
        if self._app is None:
            self._credential_loaded = False
            return
        try:
            firebase_admin.delete_app(self._app)
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("Firebase delete_app failed during shutdown: %s", exc)
        self._app = None
        self._credential_loaded = False

    def get_app(self) -> firebase_admin.App:
        """Return the cached :class:`firebase_admin.App` (raises if uninitialized)."""
        if self._app is None:
            raise FirebaseInitializationException(
                "Firebase is not initialized; call initialize() first", code="not_initialized"
            )
        return self._app

    def get_messaging(self) -> Any:
      
        if self._app is None:
            raise FirebaseInitializationException(
                "Firebase is not initialized; call initialize() first", code="not_initialized"
            )
        return _messaging


_firebase_client: FirebaseClient | None = None


def get_firebase_client() -> FirebaseClient:
    
    global _firebase_client  # noqa: PLW0603
    if _firebase_client is None:
        _firebase_client = FirebaseClient()
    return _firebase_client


def set_firebase_client(client: FirebaseClient | None) -> None:
   
    global _firebase_client  # noqa: PLW0603
    _firebase_client = client


__all__ = [
    "AppFactory",
    "CredentialsFactory",
    "FirebaseClient",
    "FirebaseConfigurationException",
    "FirebaseCredentialException",
    "FirebaseInitializationException",
    "get_firebase_client",
    "set_firebase_client",
]
