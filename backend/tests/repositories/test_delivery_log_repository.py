"""Tests for :class:`DeliveryLogRepository`.

Covers the four delivery-log-specific query helpers
(``get_by_notification``, ``get_by_device``,
``list_failed``, ``increment_retry``) and the repository's
wiring.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.delivery_log import DeliveryLog, DeliveryStatus
from app.repositories.delivery_log_repository import DeliveryLogRepository


# ---------------------------------------------------------------------------
# Wiring
# ---------------------------------------------------------------------------


class TestDeliveryLogRepositoryWiring:
    def test_model_class_is_delivery_log(self, delivery_log_repo: DeliveryLogRepository) -> None:
        assert delivery_log_repo.model is DeliveryLog

    def test_stores_session(
        self, delivery_log_repo: DeliveryLogRepository, mock_session: AsyncMock
    ) -> None:
        assert delivery_log_repo._session is mock_session


# ---------------------------------------------------------------------------
# get_by_notification
# ---------------------------------------------------------------------------


class TestGetByNotification:
    async def test_returns_logs_for_notification(
        self,
        delivery_log_repo: DeliveryLogRepository,
        mock_session: AsyncMock,
        make_delivery_log,
        make_scalars_result,
    ) -> None:
        notification_id = uuid.uuid4()
        logs = [
            make_delivery_log(notification_id=notification_id, retry_count=0),
            make_delivery_log(notification_id=notification_id, retry_count=1),
        ]
        mock_session.execute.return_value = make_scalars_result(logs)

        result = await delivery_log_repo.get_by_notification(notification_id)

        assert result == logs
        mock_session.execute.assert_awaited_once()

    async def test_empty_for_notification_with_no_logs(
        self, delivery_log_repo: DeliveryLogRepository, mock_session: AsyncMock, make_scalars_result
    ) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        result = await delivery_log_repo.get_by_notification(uuid.uuid4())

        assert result == []

    async def test_supports_pagination(
        self, delivery_log_repo: DeliveryLogRepository, mock_session: AsyncMock, make_scalars_result
    ) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        await delivery_log_repo.get_by_notification(
            uuid.uuid4(), skip=0, limit=5
        )

        mock_session.execute.assert_awaited_once()


# ---------------------------------------------------------------------------
# get_by_device
# ---------------------------------------------------------------------------


class TestGetByDevice:
    async def test_returns_logs_for_device(
        self,
        delivery_log_repo: DeliveryLogRepository,
        mock_session: AsyncMock,
        make_delivery_log,
        make_scalars_result,
    ) -> None:
        device_id = uuid.uuid4()
        logs = [
            make_delivery_log(device_id=device_id, retry_count=0),
            make_delivery_log(device_id=device_id, retry_count=1),
        ]
        mock_session.execute.return_value = make_scalars_result(logs)

        result = await delivery_log_repo.get_by_device(device_id)

        assert result == logs
        mock_session.execute.assert_awaited_once()

    async def test_empty_for_device_with_no_logs(
        self, delivery_log_repo: DeliveryLogRepository, mock_session: AsyncMock, make_scalars_result
    ) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        result = await delivery_log_repo.get_by_device(uuid.uuid4())

        assert result == []

    async def test_supports_pagination(
        self, delivery_log_repo: DeliveryLogRepository, mock_session: AsyncMock, make_scalars_result
    ) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        await delivery_log_repo.get_by_device(uuid.uuid4(), skip=0, limit=5)

        mock_session.execute.assert_awaited_once()


# ---------------------------------------------------------------------------
# get_by_user
# ---------------------------------------------------------------------------


class TestGetByUser:
    async def test_returns_logs_for_user(
        self,
        delivery_log_repo: DeliveryLogRepository,
        mock_session: AsyncMock,
        make_delivery_log,
        make_scalars_result,
    ) -> None:
        logs = [
            make_delivery_log(retry_count=0),
            make_delivery_log(retry_count=1),
        ]
        mock_session.execute.return_value = make_scalars_result(logs)

        result = await delivery_log_repo.get_by_user(uuid.uuid4())

        assert result == logs
        mock_session.execute.assert_awaited_once()

    async def test_empty_for_user_with_no_notifications(
        self, delivery_log_repo: DeliveryLogRepository, mock_session: AsyncMock, make_scalars_result
    ) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        result = await delivery_log_repo.get_by_user(uuid.uuid4())

        assert result == []

    async def test_supports_pagination(
        self, delivery_log_repo: DeliveryLogRepository, mock_session: AsyncMock, make_scalars_result
    ) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        await delivery_log_repo.get_by_user(uuid.uuid4(), skip=10, limit=5)

        mock_session.execute.assert_awaited_once()


# ---------------------------------------------------------------------------
# list_failed
# ---------------------------------------------------------------------------


class TestListFailed:
    async def test_returns_failed_logs(
        self,
        delivery_log_repo: DeliveryLogRepository,
        mock_session: AsyncMock,
        make_delivery_log,
        make_scalars_result,
    ) -> None:
        logs = [
            make_delivery_log(status=DeliveryStatus.FAILED),
            make_delivery_log(status=DeliveryStatus.INVALID_TOKEN),
        ]
        mock_session.execute.return_value = make_scalars_result(logs)

        result = await delivery_log_repo.list_failed()

        assert result == logs
        mock_session.execute.assert_awaited_once()

    async def test_empty_when_no_failures(
        self, delivery_log_repo: DeliveryLogRepository, mock_session: AsyncMock, make_scalars_result
    ) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        result = await delivery_log_repo.list_failed()

        assert result == []

    async def test_supports_pagination(
        self, delivery_log_repo: DeliveryLogRepository, mock_session: AsyncMock, make_scalars_result
    ) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        await delivery_log_repo.list_failed(skip=0, limit=5)

        mock_session.execute.assert_awaited_once()


# ---------------------------------------------------------------------------
# increment_retry
# ---------------------------------------------------------------------------


class TestIncrementRetry:
    async def test_increments_retry_count(
        self,
        delivery_log_repo: DeliveryLogRepository,
        mock_session: AsyncMock,
        make_delivery_log,
        make_scalar_result,
    ) -> None:
        log = make_delivery_log(retry_count=2)
        mock_session.execute.return_value = make_scalar_result(log)

        result = await delivery_log_repo.increment_retry(log.id)

        assert result is log
        assert log.retry_count == 3
        mock_session.flush.assert_awaited_once()

    async def test_increments_from_zero(
        self,
        delivery_log_repo: DeliveryLogRepository,
        mock_session: AsyncMock,
        make_delivery_log,
        make_scalar_result,
    ) -> None:
        log = make_delivery_log(retry_count=0)
        mock_session.execute.return_value = make_scalar_result(log)

        await delivery_log_repo.increment_retry(log.id)

        assert log.retry_count == 1

    async def test_returns_none_when_log_not_found(
        self, delivery_log_repo: DeliveryLogRepository, mock_session: AsyncMock, make_scalar_result
    ) -> None:
        mock_session.execute.return_value = make_scalar_result(None)

        result = await delivery_log_repo.increment_retry(uuid.uuid4())

        assert result is None
        mock_session.flush.assert_not_awaited()

    async def test_does_not_modify_other_fields(
        self,
        delivery_log_repo: DeliveryLogRepository,
        mock_session: AsyncMock,
        make_delivery_log,
        make_scalar_result,
    ) -> None:
        log = make_delivery_log(
            status=DeliveryStatus.FAILED,
            error_code="INVALID_TOKEN",
            error_message="bad token",
            retry_count=0,
        )
        mock_session.execute.return_value = make_scalar_result(log)

        await delivery_log_repo.increment_retry(log.id)

        assert log.retry_count == 1
        assert log.status is DeliveryStatus.FAILED
        assert log.error_code == "INVALID_TOKEN"
        assert log.error_message == "bad token"
