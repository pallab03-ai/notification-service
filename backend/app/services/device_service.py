"""Device-domain business logic."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.models.device import Device, Platform
from app.repositories.device_repository import DeviceRepository
from app.services.base import BaseService
from app.services.exceptions import (
    ConflictException,
    InfrastructureException,
    NotFoundException,
    ValidationException,
)


class DeviceService(BaseService[Device]):
    

    model = Device  # type: ignore[assignment]

    # Command-pattern entry point (kept from BaseService)

    async def execute(self, *args: Any, **kwargs: Any) -> Any:  # type: ignore[override]
        
        raise NotImplementedError(
            "DeviceService.execute is the abstract command-pattern seam. "
            "Use the typed methods (register_device, get_device_by_id, ...)."
        )

    # Helpers

    @staticmethod
    def _require_uuid(value: Any, *, name: str) -> uuid.UUID:
        if not isinstance(value, uuid.UUID):
            raise ValidationException(
                f"{name} must be a UUID", code=f"invalid_{name}"
            )
        return value

    async def _require_live(self, device_id: uuid.UUID) -> Device:
        """Return the live (non-soft-deleted) device, or raise NotFoundException."""
        device = await self._repository.get_by_id(device_id)
        if device is None or device.is_deleted:
            raise NotFoundException(
                f"Device {device_id} not found", code="device_not_found"
            )
        return device

    # Register

    async def register_device(
        self,
        *,
        user_id: uuid.UUID,
        device_token: str,
        platform: Platform,
        device_name: str | None = None,
        device_model: str | None = None,
        os_version: str | None = None,
        app_version: str | None = None,
    ) -> Device:
       
        self._require_uuid(user_id, name="user_id")

        token = (device_token or "").strip()
        if not token:
            raise ValidationException(
                "device_token must not be empty", code="empty_device_token"
            )
        if not isinstance(platform, Platform):
            raise ValidationException(
                f"platform must be a Platform member, got {platform!r}",
                code="invalid_platform",
            )

        existing = await self._repository.get_by_token(token)
        if existing is not None:
            if existing.is_deleted:
               
                await self._repository.delete(existing.id)
            elif existing.user_id == user_id:
                return existing
            else:
               
                existing.user_id = user_id
                existing.device_name = device_name or existing.device_name
                existing.device_model = device_model or existing.device_model
                existing.os_version = os_version or existing.os_version
                existing.app_version = app_version or existing.app_version
                existing.last_seen = datetime.now(timezone.utc)
                existing.is_active = True
                existing.updated_at = datetime.now(timezone.utc)
                return existing

        device = Device(
            user_id=user_id,
            device_token=token,
            platform=platform,
            device_name=device_name,
            device_model=device_model,
            os_version=os_version,
            app_version=app_version,
            is_active=True,
        )
        try:
            return await self._repository.create(device)
        except IntegrityError as exc:
            await self.rollback()
            raise ConflictException(
                f"Token {token!r} is already registered to another device",
                code="duplicate_device_token",
            ) from exc
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during device registration",
                code="db_error_register_device",
            ) from exc

    # Read

    async def get_device_by_id(
        self, device_id: uuid.UUID
    ) -> Device | None:
        """Return the device with ``device_id``, or ``None``.

        Soft-deleted devices are treated as not-found.
        """
        self._require_uuid(device_id, name="device_id")
        device = await self._repository.get_by_id(device_id)
        if device is None or device.is_deleted:
            return None
        return device

    async def get_device_by_token(
        self, device_token: str
    ) -> Device | None:
        
        token = (device_token or "").strip()
        if not token:
            raise ValidationException(
                "device_token must not be empty", code="empty_device_token"
            )
        device = await self._repository.get_by_token(token)
        if device is None or device.is_deleted:
            return None
        return device

    async def list_user_devices(
        self,
        user_id: uuid.UUID,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[Device]:
        
        self._require_uuid(user_id, name="user_id")
        if skip < 0:
            raise ValidationException(
                "skip must be >= 0", code="invalid_skip"
            )
        if limit <= 0:
            raise ValidationException(
                "limit must be > 0", code="invalid_limit"
            )
        devices = await self._repository.get_by_user(
            user_id, skip=skip, limit=limit
        )
        return [d for d in devices if not d.is_deleted]

    async def device_exists(
        self, device_id: uuid.UUID
    ) -> bool:
       
        self._require_uuid(device_id, name="device_id")
        device = await self._repository.get_by_id(device_id)
        return device is not None and not device.is_deleted

    async def count_devices(self) -> int:
        
        return await self._repository.count()

    # Update

    async def update_device(
        self,
        device_id: uuid.UUID,
        *,
        device_name: str | None = None,
        device_model: str | None = None,
        os_version: str | None = None,
        app_version: str | None = None,
        is_active: bool | None = None,
    ) -> Device:
        
        self._require_uuid(device_id, name="device_id")
        device = await self._require_live(device_id)

        if device_name is not None:
            device.device_name = device_name
        if device_model is not None:
            device.device_model = device_model
        if os_version is not None:
            device.os_version = os_version
        if app_version is not None:
            device.app_version = app_version
        if is_active is not None:
            device.is_active = is_active

        try:
            await self.flush()
            await self.refresh(device)
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during device update",
                code="db_error_update_device",
            ) from exc
        return device

    async def update_device_token(
        self, device_id: uuid.UUID, new_token: str
    ) -> Device:
       
        self._require_uuid(device_id, name="device_id")
        token = (new_token or "").strip()
        if not token:
            raise ValidationException(
                "new_token must not be empty", code="empty_device_token"
            )

        device = await self._require_live(device_id)

        if token == device.device_token:
            # No-op rotation; still bump last_seen so the
            # caller sees a fresh heartbeat.
            now = datetime.now(timezone.utc)
            try:
                return await self._repository.update_last_seen(
                    device.id, now
                ) or device
            except SQLAlchemyError as exc:
                await self.rollback()
                raise InfrastructureException(
                    "Database error during device last-seen update",
                    code="db_error_update_last_seen",
                ) from exc

        holder = await self._repository.get_by_token(token)
        if holder is not None and not holder.is_deleted and holder.id != device.id:
            raise ConflictException(
                f"Token {token!r} is already registered to another device",
                code="duplicate_device_token",
            )

        device.device_token = token
        device.last_seen = datetime.now(timezone.utc)
        try:
            await self.flush()
            await self.refresh(device)
        except IntegrityError as exc:
            await self.rollback()
            raise ConflictException(
                f"Token {token!r} is already registered to another device",
                code="duplicate_device_token",
            ) from exc
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during device token update",
                code="db_error_update_device_token",
            ) from exc
        return device

    async def update_last_seen(
        self, device_id: uuid.UUID
    ) -> Device:
        
        self._require_uuid(device_id, name="device_id")
       
        await self._require_live(device_id)
        try:
            updated = await self._repository.update_last_seen(
                device_id, datetime.now(timezone.utc)
            )
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during device last-seen update",
                code="db_error_update_last_seen",
            ) from exc
        if updated is None:
            raise NotFoundException(
                f"Device {device_id} not found", code="device_not_found"
            )
        return updated

    async def activate_device(
        self, device_id: uuid.UUID
    ) -> Device:
        
        self._require_uuid(device_id, name="device_id")
        device = await self._require_live(device_id)
        if device.is_active:
            return device
        device.is_active = True
        try:
            await self.flush()
            await self.refresh(device)
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during device activation",
                code="db_error_activate_device",
            ) from exc
        return device

    async def deactivate_device(
        self, device_id: uuid.UUID
    ) -> Device:
       
        self._require_uuid(device_id, name="device_id")
        device = await self._require_live(device_id)
        if not device.is_active:
            return device
        device.is_active = False
        try:
            await self.flush()
            await self.refresh(device)
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during device deactivation",
                code="db_error_deactivate_device",
            ) from exc
        return device

    # Delete

    async def delete_device(
        self, device_id: uuid.UUID
    ) -> bool:
        
        self._require_uuid(device_id, name="device_id")
        device = await self._repository.get_by_id(device_id)
        if device is None or device.is_deleted:
            return False
        try:
            await self._repository.soft_delete(device_id)
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during device delete",
                code="db_error_delete_device",
            ) from exc
        return True
