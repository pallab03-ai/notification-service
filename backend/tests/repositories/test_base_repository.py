"""Tests for the generic :class:`BaseRepository`.

The base class is exercised through a thin concrete subclass
(``UserRepository``) so that the tests are realistic, and
each method's interaction with the :class:`AsyncSession` is
verified directly.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from sqlalchemy import Integer
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.user import User
from app.repositories.base import BaseRepository
from app.repositories.user_repository import UserRepository


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


class TestConstruction:
    def test_requires_session_and_model(self) -> None:
        with pytest.raises(TypeError):
            UserRepository()  # type: ignore[call-arg]

    def test_stores_session_and_model(self) -> None:
        from unittest.mock import AsyncMock

        session = AsyncMock(spec=AsyncSession)
        repo = UserRepository(session)
        assert repo._session is session
        assert repo.model is User

    def test_subclass_can_be_constructed_directly(self) -> None:
        from unittest.mock import AsyncMock

        session = AsyncMock(spec=AsyncSession)

        class DirectSubclass(BaseRepository[User]):
            def __init__(self, s: AsyncSession) -> None:
                super().__init__(s, User)

        repo = DirectSubclass(session)
        assert repo.model is User


# ---------------------------------------------------------------------------
# get_by_id / get
# ---------------------------------------------------------------------------


class TestGetById:
    async def test_returns_entity_when_found(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_user, make_scalar_result
    ) -> None:
        user = make_user()
        mock_session.execute.return_value = make_scalar_result(user)

        result = await user_repo.get_by_id(user.id)

        assert result is user
        mock_session.execute.assert_awaited_once()

    async def test_returns_none_when_not_found(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_scalar_result
    ) -> None:
        mock_session.execute.return_value = make_scalar_result(None)

        result = await user_repo.get_by_id(uuid.uuid4())

        assert result is None

    async def test_get_aliases_get_by_id(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_user, make_scalar_result
    ) -> None:
        user = make_user()
        mock_session.execute.return_value = make_scalar_result(user)

        result = await user_repo.get(user.id)

        assert result is user


# ---------------------------------------------------------------------------
# get_all / list
# ---------------------------------------------------------------------------


class TestGetAll:
    async def test_returns_page_of_entities(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_user, make_scalars_result
    ) -> None:
        users = [make_user(), make_user(), make_user()]
        mock_session.execute.return_value = make_scalars_result(users)

        result = await user_repo.get_all(skip=0, limit=10)

        assert result == users
        mock_session.execute.assert_awaited_once()

    async def test_default_pagination(self, user_repo: UserRepository, mock_session: AsyncMock, make_scalars_result) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        await user_repo.get_all()

        mock_session.execute.assert_awaited_once()

    async def test_list_is_alias_for_get_all(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_user, make_scalars_result
    ) -> None:
        users = [make_user()]
        mock_session.execute.return_value = make_scalars_result(users)

        via_list = await user_repo.list(skip=5, limit=20)
        via_get_all = await user_repo.get_all(skip=5, limit=20)

        assert via_list == via_get_all == users


# ---------------------------------------------------------------------------
# filter_by
# ---------------------------------------------------------------------------


class TestFilterBy:
    async def test_returns_matching_entities(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_user, make_scalars_result
    ) -> None:
        users = [make_user(is_active=True)]
        mock_session.execute.return_value = make_scalars_result(users)

        result = await user_repo.filter_by(is_active=True)

        assert result == users
        mock_session.execute.assert_awaited_once()

    async def test_empty_filter_by(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_scalars_result
    ) -> None:
        mock_session.execute.return_value = make_scalars_result([])

        result = await user_repo.filter_by()

        assert result == []


# ---------------------------------------------------------------------------
# exists
# ---------------------------------------------------------------------------


class TestExists:
    async def test_returns_true_when_row_exists(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_scalar_one_result
    ) -> None:
        mock_session.execute.return_value = make_scalar_one_result(1)

        result = await user_repo.exists(uuid.uuid4())

        assert result is True

    async def test_returns_false_when_row_missing(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_scalar_one_result
    ) -> None:
        mock_session.execute.return_value = make_scalar_one_result(0)

        result = await user_repo.exists(uuid.uuid4())

        assert result is False


# ---------------------------------------------------------------------------
# count
# ---------------------------------------------------------------------------


class TestCount:
    async def test_returns_count(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_scalar_one_result
    ) -> None:
        mock_session.execute.return_value = make_scalar_one_result(42)

        result = await user_repo.count()

        assert result == 42

    async def test_returns_zero_when_empty(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_scalar_one_result
    ) -> None:
        mock_session.execute.return_value = make_scalar_one_result(0)

        result = await user_repo.count()

        assert result == 0


# ---------------------------------------------------------------------------
# paginate
# ---------------------------------------------------------------------------


class TestPaginate:
    async def test_returns_items_and_total(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_user, make_scalars_result, make_scalar_one_result
    ) -> None:
        users = [make_user(), make_user()]
        mock_session.execute.side_effect = [
            make_scalars_result(users),
            make_scalar_one_result(100),
        ]

        items, total = await user_repo.paginate(skip=0, limit=10)

        assert items == users
        assert total == 100
        assert mock_session.execute.await_count == 2

    async def test_empty_page(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_scalars_result, make_scalar_one_result
    ) -> None:
        mock_session.execute.side_effect = [
            make_scalars_result([]),
            make_scalar_one_result(0),
        ]

        items, total = await user_repo.paginate(skip=0, limit=10)

        assert items == []
        assert total == 0


# ---------------------------------------------------------------------------
# create
# ---------------------------------------------------------------------------


class TestCreate:
    async def test_adds_to_session_and_flushes(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_user
    ) -> None:
        user = make_user()

        result = await user_repo.create(user)

        assert result is user
        mock_session.add.assert_called_once_with(user)
        mock_session.flush.assert_awaited_once()

    async def test_does_not_commit(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_user
    ) -> None:
        user = make_user()

        await user_repo.create(user)

        # ``commit`` must not be called by the repository —
        # the caller (service / FastAPI dependency) owns the
        # unit of work.
        assert not hasattr(mock_session, "commit") or not mock_session.commit.called


# ---------------------------------------------------------------------------
# update
# ---------------------------------------------------------------------------


class TestUpdate:
    async def test_updates_existing_entity(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_user, make_scalar_result
    ) -> None:
        existing = make_user(email="old@example.com", password_hash="h")
        new_obj = make_user(email="new@example.com", password_hash="h2")

        mock_session.execute.return_value = make_scalar_result(existing)

        result = await user_repo.update(existing.id, new_obj)

        assert result is existing
        assert existing.email == "new@example.com"
        assert existing.password_hash == "h2"
        mock_session.flush.assert_awaited_once()

    async def test_preserves_server_managed_fields(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_user, make_scalar_result
    ) -> None:
        original_id = uuid.uuid4()
        original_created = datetime(2025, 1, 1, tzinfo=timezone.utc)
        existing = make_user(id=original_id)
        existing.created_at = original_created
        new_obj = make_user(email="new@example.com", password_hash="h2")
        new_obj.id = uuid.uuid4()  # different id
        new_obj.created_at = datetime(2030, 1, 1, tzinfo=timezone.utc)

        mock_session.execute.return_value = make_scalar_result(existing)

        await user_repo.update(original_id, new_obj)

        assert existing.id == original_id
        assert existing.created_at == original_created

    async def test_returns_none_when_not_found(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_user, make_scalar_result
    ) -> None:
        mock_session.execute.return_value = make_scalar_result(None)

        new_obj = make_user()
        result = await user_repo.update(uuid.uuid4(), new_obj)

        assert result is None
        mock_session.flush.assert_not_awaited()


# ---------------------------------------------------------------------------
# delete
# ---------------------------------------------------------------------------


class TestDelete:
    async def test_returns_true_when_row_removed(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_delete_result
    ) -> None:
        mock_session.execute.return_value = make_delete_result(rowcount=1)

        result = await user_repo.delete(uuid.uuid4())

        assert result is True
        mock_session.execute.assert_awaited_once()
        mock_session.flush.assert_awaited_once()

    async def test_returns_false_when_no_row(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_delete_result
    ) -> None:
        mock_session.execute.return_value = make_delete_result(rowcount=0)

        result = await user_repo.delete(uuid.uuid4())

        assert result is False


# ---------------------------------------------------------------------------
# soft_delete
# ---------------------------------------------------------------------------


class TestSoftDelete:
    async def test_marks_entity_as_deleted(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_user, make_scalar_result
    ) -> None:
        user = make_user()
        mock_session.execute.return_value = make_scalar_result(user)

        result = await user_repo.soft_delete(user.id)

        assert result is user
        assert user.is_deleted is True
        assert user.deleted_at is not None
        mock_session.flush.assert_awaited_once()

    async def test_returns_none_when_not_found(
        self, user_repo: UserRepository, mock_session: AsyncMock, make_scalar_result
    ) -> None:
        mock_session.execute.return_value = make_scalar_result(None)

        result = await user_repo.soft_delete(uuid.uuid4())

        assert result is None
        mock_session.flush.assert_not_awaited()

    async def test_raises_when_model_lacks_soft_delete_mixin(
        self, mock_session: AsyncMock, make_scalar_result
    ) -> None:
        # A model that does not use ``SoftDeleteMixin`` is a
        # programming error. The repository raises
        # ``AttributeError`` rather than silently setting
        # attributes that do not exist.
        class _NoSoftDelete(Base):
            __tablename__ = "_no_soft_delete"
            id: Mapped[int] = mapped_column(Integer, primary_key=True)

        class _Repo(BaseRepository[_NoSoftDelete]):
            def __init__(self) -> None:
                super().__init__(mock_session, _NoSoftDelete)

        entity = _NoSoftDelete()
        mock_session.execute.return_value = make_scalar_result(entity)

        with pytest.raises(AttributeError):
            await _Repo().soft_delete(1)


# ---------------------------------------------------------------------------
# Protocol satisfaction
# ---------------------------------------------------------------------------


class TestProtocolSatisfaction:
    def test_user_repository_is_a_repository(self) -> None:
        # The Phase 1.5 ``Repository`` Protocol is
        # ``runtime_checkable``; ``isinstance`` confirms the
        # concrete repository structurally satisfies it.
        from app.interfaces.repository import Repository
        from unittest.mock import AsyncMock

        repo = UserRepository(AsyncMock(spec=AsyncSession))
        assert isinstance(repo, Repository)
