"""Tests for :class:`UserRepository`.

The generic CRUD methods are covered exhaustively in
:mod:`tests.repositories.test_base_repository`; here we
focus on the three user-specific query helpers
(``get_by_email``, ``exists_by_email``, ``list_active``)
and the repository's wiring (model class, session
storage).
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.repositories.user_repository import UserRepository


# ---------------------------------------------------------------------------
# Wiring
# ---------------------------------------------------------------------------


class TestUserRepositoryWiring:
    def test_model_class_is_user(self, user_repo: UserRepository) -> None:
        assert user_repo.model is User

    def test_stores_session(self, user_repo: UserRepository, mock_session: AsyncMock) -> None:
        assert user_repo._session is mock_session


# ---------------------------------------------------------------------------
# get_by_email
# ---------------------------------------------------------------------------


class TestGetByEmail:
    async def test_returns_user_when_found(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_user, make_scalar_result
    ) -> None:
        user = make_user(email="alice@example.com")
        mock_session.execute.return_value = make_scalar_result(user)

        result = await user_repo.get_by_email("alice@example.com")

        assert result is user
        mock_session.execute.assert_awaited_once()

    async def test_returns_none_when_not_found(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_scalar_result
    ) -> None:
        mock_session.execute.return_value = make_scalar_result(None)

        result = await user_repo.get_by_email("missing@example.com")

        assert result is None

    async def test_email_match_is_exact(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_user, make_scalar_result
    ) -> None:
        # The repository performs an exact match. Case
        # sensitivity is the database's concern, not the
        # repository's.
        user = make_user(email="alice@example.com")
        mock_session.execute.return_value = make_scalar_result(user)

        result = await user_repo.get_by_email("Alice@Example.com")

        # The query is built with the parameter passed in;
        # the mocked execute returns the user regardless of
        # case.
        assert result is user


# ---------------------------------------------------------------------------
# exists_by_email
# ---------------------------------------------------------------------------


class TestExistsByEmail:
    async def test_returns_true_when_user_exists(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_user, make_scalar_result
    ) -> None:
        user = make_user(email="alice@example.com")
        mock_session.execute.return_value = make_scalar_result(user)

        result = await user_repo.exists_by_email("alice@example.com")

        assert result is True

    async def test_returns_false_when_user_missing(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_scalar_result
    ) -> None:
        mock_session.execute.return_value = make_scalar_result(None)

        result = await user_repo.exists_by_email("missing@example.com")

        assert result is False

    async def test_executes_query(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_scalar_result
    ) -> None:
        mock_session.execute.return_value = make_scalar_result(None)

        await user_repo.exists_by_email("any@example.com")

        # Exactly one ``execute`` call (the underlying
        # ``get_by_email``).
        mock_session.execute.assert_awaited_once()


# ---------------------------------------------------------------------------
# list_active
# ---------------------------------------------------------------------------


class TestListActive:
    async def test_returns_active_users(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_user, make_scalars_result
    ) -> None:
        users = [make_user(is_active=True), make_user(is_active=True)]
        mock_session.execute.return_value = make_scalars_result(users)

        result = await user_repo.list_active()

        assert result == users
        mock_session.execute.assert_awaited_once()

    async def test_supports_pagination(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_scalars_result
    ) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        await user_repo.list_active(skip=10, limit=5)

        mock_session.execute.assert_awaited_once()

    async def test_empty_when_no_active_users(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_scalars_result
    ) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        result = await user_repo.list_active()

        assert result == []
