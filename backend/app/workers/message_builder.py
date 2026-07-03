"""Firebase Cloud Messaging message builder."""

from __future__ import annotations

import uuid
from typing import Any

from firebase_admin import messaging

from app.models.device import Device, Platform
from app.models.notification import Notification, Priority

DEFAULT_TTL_SECONDS: int = 4 * 60 * 60
MAX_TITLE_LENGTH: int = 255
MAX_BODY_LENGTH: int = 4096

_FCM_PRIORITY_NORMAL: str = "normal"
_FCM_PRIORITY_HIGH: str = "high"

_PRIORITY_TO_FCM: dict[Priority, str] = {
    Priority.LOW: _FCM_PRIORITY_NORMAL,
    Priority.NORMAL: _FCM_PRIORITY_NORMAL,
    Priority.HIGH: _FCM_PRIORITY_HIGH,
    Priority.CRITICAL: _FCM_PRIORITY_HIGH,
}


class MessageBuildException(Exception):  # noqa: N818

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.__class__.__name__

    def __str__(self) -> str:
        return self.message

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(code={self.code!r}, message={self.message!r})"


def _coerce_data_value(value: Any) -> str:
    """Coerce data payload value to str (FCM requires dict[str, str])."""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    return str(value)


class FirebaseMessageBuilder:

    def __init__(self, *, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> None:
        if not isinstance(ttl_seconds, int) or isinstance(ttl_seconds, bool):
            raise TypeError(f"ttl_seconds must be an int, got {type(ttl_seconds).__name__}")
        if ttl_seconds <= 0:
            raise ValueError(f"ttl_seconds must be > 0, got {ttl_seconds}")
        self._ttl_seconds = ttl_seconds

    @property
    def ttl_seconds(self) -> int:
        return self._ttl_seconds

    def build(self, notification: Notification, device: Device) -> messaging.Message:
        title = (notification.title or "").strip()
        body = (notification.body or "").strip()

        if device.platform != Platform.ANDROID:
            raise MessageBuildException(
                f"platform {device.platform.value!r} is not supported; only ANDROID",
                code="unsupported_platform",
            )

        token = (device.device_token or "").strip()
        if not token:
            raise MessageBuildException("device_token must not be empty", code="empty_device_token")

        data = self._build_data(notification.data_payload)
        silent = not title and not body and data

        msg_kwargs: dict[str, Any] = {
            "token": token,
            "data": data,
            "android": self._build_android_config(notification),
        }
        if not silent:
            if not title:
                raise MessageBuildException("title must not be empty", code="empty_title")
            if len(title) > MAX_TITLE_LENGTH:
                raise MessageBuildException(
                    f"title must be at most {MAX_TITLE_LENGTH} characters", code="title_too_long"
                )
            if not body:
                raise MessageBuildException("body must not be empty", code="empty_body")
            if len(body) > MAX_BODY_LENGTH:
                raise MessageBuildException(
                    f"body must be at most {MAX_BODY_LENGTH} characters", code="body_too_long"
                )
            msg_kwargs["notification"] = messaging.Notification(title=title, body=body)

        return messaging.Message(**msg_kwargs)

    @staticmethod
    def _build_data(payload: dict[str, Any] | None) -> dict[str, str]:
        if not payload:
            return {}
        result: dict[str, str] = {}
        for raw_key, value in payload.items():
            key = raw_key if isinstance(raw_key, str) else str(raw_key)
            try:
                result[key] = _coerce_data_value(value)
            except Exception as exc:  # pragma: no cover - defensive
                raise MessageBuildException(
                    f"data_payload[{key!r}] could not be coerced to str: {exc}",
                    code="invalid_data_value",
                ) from exc
        return result

    def _build_android_config(self, notification: Notification) -> messaging.AndroidConfig:
        priority = _PRIORITY_TO_FCM.get(notification.priority, _FCM_PRIORITY_NORMAL)
        return messaging.AndroidConfig(
            priority=priority,
            ttl=self._ttl_seconds,
            collapse_key=str(notification.id),
        )


__all__ = [
    "DEFAULT_TTL_SECONDS",
    "MAX_BODY_LENGTH",
    "MAX_TITLE_LENGTH",
    "FirebaseMessageBuilder",
    "MessageBuildException",
]
