"""Real-DB integration tests for the :class:`UserRepository`.

These tests run against a live PostgreSQL instance — see
``tests/integration/conftest.py`` for the connection details. They
verify the SQLAlchemy queries the repository actually issues
(``SELECT … FROM users WHERE …`` etc.) rather than just the session
calls the mock-based suite already covers.

Marked with ``@pytest.mark.integration`` so they are excluded from
the default ``pytest`` invocation; run with ``pytest -m integration``.
"""

from __future__ import annotations

import uuid

import pytest

from app.models.user import User
from app.repositories.user_repository import UserRepository


pytestmark = pytest.mark.integration


def _make_user(
    *,
    email: str = "alice@example.com",
    full_name: str = "Alice Liddell",
    is_active: bool = True,
    is_verified: bool = False,
    password_hash: str = "hashed-not-plaintext",
) -> User:
    return User(
        id=uuid.uuid4(),
        email=email,
        full_name=full_name,
        is_active=is_active,
        is_verified=is_verified,
        password_hash=password_hash,
    )


# ---------------------------------------------------------------------------
# create / get_by_id
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_user_persists_row(db_session) -> None:
    repo = UserRepository(db_session)
    user = _make_user()

    created = await repo.create(user)
    await db_session.flush()

    assert created.id == user.id
    assert created.email == user.email
    assert created.password_hash == "hashed-not-plaintext"

    # The row is actually in the database — re-read it via the same
    # session and confirm the values come back intact.
    fetched = await repo.get_by_id(user.id)
    assert fetched is not None
    assert fetched.email == "alice@example.com"
    assert fetched.password_hash == "hashed-not-plaintext"


@pytest.mark.asyncio
async def test_get_by_id_returns_none_for_unknown_id(db_session) -> None:
    repo = UserRepository(db_session)
    fetched = await repo.get_by_id(uuid.uuid4())
    assert fetched is None


# ---------------------------------------------------------------------------
# get_by_email / exists_by_email
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_by_email_returns_user(db_session) -> None:
    repo = UserRepository(db_session)
    user = _make_user(email="bob@example.com")
    await repo.create(user)
    await db_session.flush()

    fetched = await repo.get_by_email("bob@example.com")
    assert fetched is not None
    assert fetched.id == user.id


@pytest.mark.asyncio
async def test_get_by_email_returns_none_for_unknown(db_session) -> None:
    repo = UserRepository(db_session)
    fetched = await repo.get_by_email("nobody@example.com")
    assert fetched is None


@pytest.mark.asyncio
async def test_exists_by_email(db_session) -> None:
    repo = UserRepository(db_session)
    user = _make_user(email="carol@example.com")
    await repo.create(user)
    await db_session.flush()

    assert await repo.exists_by_email("carol@example.com") is True
    assert await repo.exists_by_email("nobody@example.com") is False


# ---------------------------------------------------------------------------
# list_active
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_list_active_filters_inactive(db_session) -> None:
    repo = UserRepository(db_session)
    active1 = _make_user(email="active1@example.com", is_active=True)
    active2 = _make_user(email="active2@example.com", is_active=True)
    inactive = _make_user(email="inactive@example.com", is_active=False)
    for u in (active1, active2, inactive):
        await repo.create(u)
    await db_session.flush()

    actives = await repo.list_active()
    emails = {u.email for u in actives}
    assert emails == {"active1@example.com", "active2@example.com"}


# ---------------------------------------------------------------------------
# update
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_mutates_persisted_row(db_session) -> None:
    repo = UserRepository(db_session)
    user = _make_user(email="dave@example.com", full_name="Dave")
    await repo.create(user)
    await db_session.flush()

    user.full_name = "Dave Updated"
    user.is_verified = True
    updated = await repo.update(user.id, user)
    await db_session.flush()

    assert updated is not None
    assert updated.full_name == "Dave Updated"
    assert updated.is_verified is True

    fetched = await repo.get_by_email("dave@example.com")
    assert fetched is not None
    assert fetched.full_name == "Dave Updated"
    assert fetched.is_verified is True


# ---------------------------------------------------------------------------
# soft_delete
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_soft_delete_sets_is_deleted_and_deleted_at(db_session) -> None:
    """``soft_delete`` sets the two soft-delete columns; reads via ``get_by_id`` are not filtered.

    The repository's ``get_by_id`` is a pure ``WHERE id = ?`` — the
    soft-delete filter lives in the **service** layer (``UserService.get_user_by_id``
    treats ``is_deleted`` rows as not-found). The integration test
    pins this exact behaviour so a future refactor cannot silently
    change it.
    """
    repo = UserRepository(db_session)
    user = _make_user(email="erin@example.com")
    await repo.create(user)
    await db_session.flush()

    deleted = await repo.soft_delete(user.id)
    await db_session.flush()
    assert deleted is not None
    assert deleted.is_deleted is True
    assert deleted.deleted_at is not None

    # The row is still in the table (only the soft-delete columns moved).
    raw = await db_session.execute(
        __import__("sqlalchemy").text(
            "SELECT is_deleted, deleted_at IS NOT NULL FROM users WHERE id = :id"
        ),
        {"id": str(user.id)},
    )
    row = raw.one()
    assert row[0] is True
    assert row[1] is True

    # ``BaseRepository.get_by_id`` does not filter on ``is_deleted``
    # — the row is still visible at the repo layer.
    fetched = await repo.get_by_id(user.id)
    assert fetched is not None
    assert fetched.is_deleted is True


# ---------------------------------------------------------------------------
# unique constraint
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_email_unique_constraint(db_session) -> None:
    """Inserting two users with the same email raises :class:`IntegrityError`."""
    from sqlalchemy.exc import IntegrityError

    repo = UserRepository(db_session)
    await repo.create(_make_user(email="dup@example.com"))
    await db_session.flush()

    with pytest.raises(IntegrityError):
        await repo.create(_make_user(email="dup@example.com"))
        await db_session.flush()


# ---------------------------------------------------------------------------
# pagination
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_paginate_orders_by_pk_and_offsets(db_session) -> None:
    repo = UserRepository(db_session)
    for i in range(5):
        await repo.create(_make_user(email=f"u{i}@example.com"))
    await db_session.flush()

    page1, total1 = await repo.paginate(skip=0, limit=2)
    page2, total2 = await repo.paginate(skip=2, limit=2)
    assert total1 == total2 == 5
    assert len(page1) == 2
    assert len(page2) == 2
    assert {u.email for u in page1}.isdisjoint({u.email for u in page2})
