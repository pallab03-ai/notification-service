"""User-domain business logic."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.services.base import BaseService
from app.services.exceptions import (
    ConflictException,
    InfrastructureException,
    NotFoundException,
    ValidationException,
)


class UserService(BaseService[User]):
    

    model = User  # type: ignore[assignment]

    # Command-pattern entry point (kept from BaseService)

    async def execute(self, *args: Any, **kwargs: Any) -> Any: 
        raise NotImplementedError(
            "UserService.execute is the abstract command-pattern seam. "
            "Use the typed methods (create_user, get_user_by_id, ...)."
        )

  

    async def create_user(
        self,
        *,
        email: str,
        password_hash: str,
        full_name: str | None = None,
    ) -> User:
        
        normalised_email = email.strip().lower() if email else ""
        if not normalised_email:
            raise ValidationException(
                "email must not be empty", code="empty_email"
            )
        if not password_hash:
            raise ValidationException(
                "password_hash must not be empty", code="empty_password_hash"
            )

        existing = await self._repository.get_by_email(normalised_email)
        if existing is not None and not existing.is_deleted:
            raise ConflictException(
                f"User with email {normalised_email!r} already exists",
                code="duplicate_email",
            )

        user = User(
            email=normalised_email,
            password_hash=password_hash,
            full_name=full_name,
        )
        try:
            return await self._repository.create(user)
        except IntegrityError as exc:
            await self.rollback()
            raise ConflictException(
                f"User with email {normalised_email!r} already exists",
                code="duplicate_email",
            ) from exc
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during user creation",
                code="db_error_create_user",
            ) from exc

    # Read

    async def get_user_by_id(self, user_id: uuid.UUID) -> User | None:
        
        if not isinstance(user_id, uuid.UUID):
            raise ValidationException(
                "user_id must be a UUID", code="invalid_user_id"
            )
        user = await self._repository.get_by_id(user_id)
        if user is None or user.is_deleted:
            return None
        return user

    async def get_user_by_email(self, email: str) -> User | None:
       
        if not email or not email.strip():
            raise ValidationException(
                "email must not be empty", code="empty_email"
            )
        normalised = email.strip().lower()
        user = await self._repository.get_by_email(normalised)
        if user is None or user.is_deleted:
            return None
        return user

    async def list_active_users(
        self, *, skip: int = 0, limit: int = 100
    ) -> list[User]:
        
        if skip < 0:
            raise ValidationException(
                "skip must be >= 0", code="invalid_skip"
            )
        if limit <= 0:
            raise ValidationException(
                "limit must be > 0", code="invalid_limit"
            )
        users = await self._repository.list_active(
            skip=skip, limit=limit
        )
        return [u for u in users if not u.is_deleted]

    async def user_exists(self, user_id: uuid.UUID) -> bool:
        """Return ``True`` if a non-soft-deleted user with ``user_id`` exists."""
        if not isinstance(user_id, uuid.UUID):
            raise ValidationException(
                "user_id must be a UUID", code="invalid_user_id"
            )
        user = await self._repository.get_by_id(user_id)
        return user is not None and not user.is_deleted

    async def count_users(self) -> int:
        
        return await self._repository.count()

    # Update

    async def update_user(
        self,
        user_id: uuid.UUID,
        *,
        email: str | None = None,
        full_name: str | None = None,
        is_active: bool | None = None,
        is_verified: bool | None = None,
    ) -> User:
        
        if not isinstance(user_id, uuid.UUID):
            raise ValidationException(
                "user_id must be a UUID", code="invalid_user_id"
            )

        user = await self._repository.get_by_id(user_id)
        if user is None or user.is_deleted:
            raise NotFoundException(
                f"User {user_id} not found", code="user_not_found"
            )

        if email is not None:
            normalised = email.strip().lower()
            if not normalised:
                raise ValidationException(
                    "email must not be empty", code="empty_email"
                )
            if normalised != user.email:
                existing = await self._repository.get_by_email(normalised)
                if existing is not None and existing.id != user_id:
                    raise ConflictException(
                        f"User with email {normalised!r} already exists",
                        code="duplicate_email",
                    )
                user.email = normalised

        if full_name is not None:
            user.full_name = full_name
        if is_active is not None:
            user.is_active = is_active
        if is_verified is not None:
            user.is_verified = is_verified

        try:
            await self.flush()
            await self.refresh(user)
        except IntegrityError as exc:
            await self.rollback()
            raise ConflictException(
                f"User with email {email!r} already exists",
                code="duplicate_email",
            ) from exc
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during user update",
                code="db_error_update_user",
            ) from exc
        return user

    # Password (auth-layer only)

    async def change_password_hash(
        self,
        *,
        user_id: uuid.UUID,
        new_password_hash: str,
    ) -> User:
        
        if not isinstance(user_id, uuid.UUID):
            raise ValidationException(
                "user_id must be a UUID", code="invalid_user_id"
            )
        if not new_password_hash:
            raise ValidationException(
                "new_password_hash must not be empty",
                code="empty_password_hash",
            )
        user = await self._repository.get_by_id(user_id)
        if user is None or user.is_deleted:
            raise NotFoundException(
                f"User {user_id} not found", code="user_not_found"
            )
        user.password_hash = new_password_hash
        await self.flush()
        await self.refresh(user)
        return user

    # Delete

    async def delete_user(self, user_id: uuid.UUID) -> bool:
        
        if not isinstance(user_id, uuid.UUID):
            raise ValidationException(
                "user_id must be a UUID", code="invalid_user_id"
            )
        user = await self._repository.get_by_id(user_id)
        if user is None or user.is_deleted:
            return False
        try:
            await self._repository.soft_delete(user_id)
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during user delete",
                code="db_error_delete_user",
            ) from exc
        return True
