"""Firebase health and introspection utilities."""

from __future__ import annotations

from typing import Any

from app.integrations.firebase_client import FirebaseClient, get_firebase_client


class FirebaseHealth:

    def __init__(self, client: FirebaseClient | None = None) -> None:
        self._client = client if client is not None else get_firebase_client()

    @property
    def client(self) -> FirebaseClient:
        return self._client

    def health_check(self) -> dict[str, Any]:
        cfg = self._client.config
        initialized = self._client.is_initialized()
        return {
            "healthy": cfg.enabled and initialized,
            "enabled": cfg.enabled,
            "initialized": initialized,
            "credential_loaded": self._client.credential_loaded(),
            "project_id": cfg.project_id,
            "sdk_version": self._client.sdk_version,
        }


__all__ = ["FirebaseHealth"]
