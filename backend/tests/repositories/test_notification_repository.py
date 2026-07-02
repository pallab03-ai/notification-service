"""Tests for :class:`NotificationRepository`.

Covers the four notification-specific query helpers
(``get_by_user``, ``list_pending``, ``list_scheduled``,
``update_status``) and the repository's wiring.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notification import (
    Notification,
    NotificationStatus,
    NotificationType,
    Priority,
)
from app.repositories.notification_repository import NotificationRepository


# ---------------------------------------------------------------------------
# Wiring
# ---------------------------------------------------------------------------


class TestNotificationRepositoryWiring:
    def test_model_class_is_notification(self, notification_repo: NotificationRepository) -> None:
        assert notification_repo.model is Notification

    def test_stores_session(self, notification_repo: NotificationRepository, mock_session: AsyncMock) -> None:
        assert notification_repo._session is mock_session


# ---------------------------------------------------------------------------
# get_by_user
# ---------------------------------------------------------------------------


class TestGetByUser:
    async def test_returns_notifications_for_user(
        self, notification_repo: NotificationRepository, mock_session: AsyncMock, make_notification, make_scalars_result
    ) -> None:
        user_id = uuid.uuid4()
        notifications = [
            make_notification(user_id=user_id, title="A"),
            make_notification(user_id=user_id, title="B"),
        ]
        mock_session.execute.return_value = make_scalars_result(notifications)

        result = await notification_repo.get_by_user(user_id)

        assert result == notifications
        mock_session.execute.assert_awaited_once()

    async def test_empty_for_user_with_no_notifications(
        self, notification_repo: NotificationRepository, mock_session: AsyncMock, make_scalars_result
    ) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        result = await notification_repo.get_by_user(uuid.uuid4())

        assert result == []

    async def test_supports_pagination(
        self, notification_repo: NotificationRepository, mock_session: AsyncMock, make_scalars_result
    ) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        await notification_repo.get_by_user(uuid.uuid4(), skip=0, limit=5)

        mock_session.execute.assert_awaited_once()


# ---------------------------------------------------------------------------
# list_pending
# ---------------------------------------------------------------------------


class TestListPending:
    async def test_returns_pending_notifications(
        self, notification_repo: NotificationRepository, mock_session: AsyncMock, make_notification, make_scalars_result
    ) -> None:
        notifications = [make_notification(status=NotificationStatus.PENDING)]
        mock_session.execute.return_value = make_scalars_result(notifications)

        result = await notification_repo.list_pending()

        assert result == notifications
        mock_session.execute.assert_awaited_once()

    async def test_empty_when_no_pending(
        self, notification_repo: NotificationRepository, mock_session: AsyncMock, make_scalars_result
    ) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        result = await notification_repo.list_pending()

        assert result == []

    async def test_supports_pagination(
        self, notification_repo: NotificationRepository, mock_session: AsyncMock, make_scalars_result
    ) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        await notification_repo.list_pending(skip=0, limit=5)

        mock_session.execute.assert_awaited_once()


# ---------------------------------------------------------------------------
# list_scheduled
# ---------------------------------------------------------------------------


class TestListScheduled:
    async def test_returns_scheduled_notifications_due_before(
        self, notification_repo: NotificationRepository, mock_session: AsyncMock, make_notification, make_scalars_result
    ) -> None:
        past = datetime.now(timezone.utc) - timedelta(hours=1)
        notifications = [make_notification(scheduled_at=past)]
        mock_session.execute.return_value = make_scalars_result(notifications)

        result = await notification_repo.list_scheduled(before=datetime.now(timezone.utc))

        assert result == notifications
        mock_session.execute.assert_awaited_once()

    async def test_default_before_is_now(
        self, notification_repo: NotificationRepository, mock_session: AsyncMock, make_scalars_result
    ) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        await notification_repo.list_scheduled()

        mock_session.execute.assert_awaited_once()

    async def test_empty_when_nothing_due(
        self, notification_repo: NotificationRepository, mock_session: AsyncMock, make_scalars_result
    ) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        result = await notification_repo.list_scheduled(
            before=datetime.now(timezone.utc)
        )

        assert result == []

    async def test_supports_pagination(
        self, notification_repo: NotificationRepository, mock_session: AsyncMock, make_scalars_result
    ) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        await notification_repo.list_scheduled(skip=0, limit=5)

        mock_session.execute.assert_awaited_once()


# ---------------------------------------------------------------------------
# update_status
# ---------------------------------------------------------------------------


class TestUpdateStatus:
    async def test_transitions_status(
        self, notification_repo: NotificationRepository, mock_session: AsyncMock, make_notification, make_scalar_result
    ) -> None:
        notification = make_notification(status=NotificationStatus.PENDING)
        mock_session.execute.return_value = make_scalar_result(notification)

        result = await notification_repo.update_status(
            notification.id, NotificationStatus.QUEUED
        )

        assert result is notification
        assert notification.status is NotificationStatus.QUEUED
        mock_session.flush.assert_awaited_once()

    async def test_returns_none_when_not_found(
        self, notification_repo: NotificationRepository, mock_session: AsyncMock, make_scalar_result
    ) -> None:
        mock_session.execute.return_value = make_scalar_result(None)

        result = await notification_repo.update_status(
            uuid.uuid4(), NotificationStatus.QUEUED
        )

        assert result is None
        mock_session.flush.assert_not_awaited()

    async def test_accepts_every_known_status(
        self, notification_repo: NotificationRepository, mock_session: AsyncMock, make_notification, make_scalar_result
    ) -> None:
        for status in NotificationStatus:
            mock_session.execute.reset_mock()
            mock_session.flush.reset_mock()
            notification = make_notification()
            mock_session.execute.return_value = make_scalar_result(notification)

            await notification_repo.update_status(notification.id, status)

            assert notification.status is status
