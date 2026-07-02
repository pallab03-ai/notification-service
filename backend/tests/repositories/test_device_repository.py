"""Tests for :class:`DeviceRepository`.

Covers the four device-specific query helpers
(``get_by_token``, ``get_by_user``, ``list_active``,
``update_last_seen``) and the repository's wiring.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.device import Device, Platform
from app.repositories.device_repository import DeviceRepository


# ---------------------------------------------------------------------------
# Wiring
# ---------------------------------------------------------------------------


class TestDeviceRepositoryWiring:
    def test_model_class_is_device(self, device_repo: DeviceRepository) -> None:
        assert device_repo.model is Device

    def test_stores_session(self, device_repo: DeviceRepository, mock_session: AsyncMock) -> None:
        assert device_repo._session is mock_session


# ---------------------------------------------------------------------------
# get_by_token
# ---------------------------------------------------------------------------


class TestGetByToken:
    async def test_returns_device_when_found(
        self, device_repo: DeviceRepository, mock_session: AsyncMock, make_device, make_scalar_result
    ) -> None:
        device = make_device(device_token="fcm-abc")
        mock_session.execute.return_value = make_scalar_result(device)

        result = await device_repo.get_by_token("fcm-abc")

        assert result is device
        mock_session.execute.assert_awaited_once()

    async def test_returns_none_when_not_found(
        self, device_repo: DeviceRepository, mock_session: AsyncMock, make_scalar_result
    ) -> None:
        mock_session.execute.return_value = make_scalar_result(None)

        result = await device_repo.get_by_token("missing-token")

        assert result is None


# ---------------------------------------------------------------------------
# get_by_user
# ---------------------------------------------------------------------------


class TestGetByUser:
    async def test_returns_devices_for_user(
        self, device_repo: DeviceRepository, mock_session: AsyncMock, make_device, make_scalars_result
    ) -> None:
        user_id = uuid.uuid4()
        devices = [
            make_device(user_id=user_id, device_token="t1"),
            make_device(user_id=user_id, device_token="t2"),
        ]
        mock_session.execute.return_value = make_scalars_result(devices)

        result = await device_repo.get_by_user(user_id)

        assert result == devices
        mock_session.execute.assert_awaited_once()

    async def test_empty_for_user_with_no_devices(
        self, device_repo: DeviceRepository, mock_session: AsyncMock, make_scalars_result
    ) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        result = await device_repo.get_by_user(uuid.uuid4())

        assert result == []

    async def test_supports_pagination(
        self, device_repo: DeviceRepository, mock_session: AsyncMock, make_scalars_result
    ) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        await device_repo.get_by_user(uuid.uuid4(), skip=0, limit=5)

        mock_session.execute.assert_awaited_once()


# ---------------------------------------------------------------------------
# list_active
# ---------------------------------------------------------------------------


class TestListActive:
    async def test_returns_active_devices(
        self, device_repo: DeviceRepository, mock_session: AsyncMock, make_device, make_scalars_result
    ) -> None:
        devices = [make_device(is_active=True)]
        mock_session.execute.return_value = make_scalars_result(devices)

        result = await device_repo.list_active()

        assert result == devices
        mock_session.execute.assert_awaited_once()

    async def test_supports_pagination(
        self, device_repo: DeviceRepository, mock_session: AsyncMock, make_scalars_result
    ) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        await device_repo.list_active(skip=10, limit=20)

        mock_session.execute.assert_awaited_once()


# ---------------------------------------------------------------------------
# update_last_seen
# ---------------------------------------------------------------------------


class TestUpdateLastSeen:
    async def test_updates_last_seen_and_returns_device(
        self, device_repo: DeviceRepository, mock_session: AsyncMock, make_device, make_scalar_result
    ) -> None:
        device = make_device()
        when = datetime.now(timezone.utc)
        mock_session.execute.return_value = make_scalar_result(device)

        result = await device_repo.update_last_seen(device.id, when)

        assert result is device
        assert device.last_seen == when
        mock_session.flush.assert_awaited_once()

    async def test_returns_none_when_device_not_found(
        self, device_repo: DeviceRepository, mock_session: AsyncMock, make_scalar_result
    ) -> None:
        mock_session.execute.return_value = make_scalar_result(None)

        result = await device_repo.update_last_seen(
            uuid.uuid4(), datetime.now(timezone.utc)
        )

        assert result is None
        mock_session.flush.assert_not_awaited()

    async def test_does_not_modify_other_fields(
        self, device_repo: DeviceRepository, mock_session: AsyncMock, make_device, make_scalar_result
    ) -> None:
        device = make_device(device_name="Original", os_version="Android 14")
        when = datetime.now(timezone.utc)
        mock_session.execute.return_value = make_scalar_result(device)

        await device_repo.update_last_seen(device.id, when)

        # Only ``last_seen`` is mutated; other fields are
        # preserved.
        assert device.device_name == "Original"
        assert device.os_version == "Android 14"
