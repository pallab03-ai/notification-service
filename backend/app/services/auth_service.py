"""Authentication business logic."""

from __future__ import annotations

import uuid
from typing import Any

from app.core.exceptions import (
    AuthenticationException,
    InvalidTokenException,
)
from app.core.jwt import JWTManager, TokenType
from app.core.password import PasswordHasher
from app.models.user import User
from app.services.base import BaseService
from app.services.exceptions import (
    AuthorizationException,
    NotFoundException,
    ValidationException,
)
from app.services.user_service import UserService


class AuthService(BaseService[User]):

    def __init__(
        self,
        user_service: UserService,
        password_hasher: PasswordHasher,
        jwt_manager: JWTManager,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._user_service = user_service
        self._password_hasher = password_hasher
        self._jwt_manager = jwt_manager

    async def execute(self, *args: Any, **kwargs: Any) -> Any:  # type: ignore[override]
        raise NotImplementedError(
            "AuthService.execute is the abstract command-pattern seam. "
            "Use the typed methods (register_user, login, ...)."
        )



    async def register_user(
        self,
        *,
        email: str,
        password: str,
        full_name: str | None = None,
    ) -> dict[str, Any]:
        hashed = self._password_hasher.hash_password(password)
        user = await self._user_service.create_user(
            email=email,
            password_hash=hashed,
            full_name=full_name,
        )
        self._logger.info("user registered: %s", user.id)
        return self._build_auth_response(user)

    async def login(
        self,
        *,
        email: str,
        password: str,
    ) -> dict[str, Any]:
        if not email or not email.strip():
            raise ValidationException(
                "email must not be empty", code="empty_email"
            )

        user = await self._user_service.get_user_by_email(email)
        if user is None:
            raise _invalid_credentials()
        if not user.is_active:
            raise AuthorizationException(
                "user is not active", code="inactive_user"
            )

        if not self._password_hasher.verify_password(
            password, user.password_hash
        ):
            raise _invalid_credentials()

        self._logger.info("user logged in: %s", user.id)
        return self._build_auth_response(user)

    async def refresh_access_token(
        self, refresh_token: str
    ) -> dict[str, Any]:
        payload = self._jwt_manager.verify_token(
            refresh_token, TokenType.REFRESH
        )
        user_id = _parse_sub_as_uuid(payload)
        user = await self._user_service.get_user_by_id(user_id)
        if user is None:
            raise InvalidTokenException(
                "user no longer exists", code="user_not_found"
            )
        if not user.is_active:
            raise AuthorizationException(
                "user is not active", code="inactive_user"
            )
        return {
            "access_token": self._jwt_manager.create_access_token(
                sub=str(user.id)
            ),
            "token_type": "bearer",
        }

    async def change_password(
        self,
        *,
        user_id: uuid.UUID,
        old_password: str,
        new_password: str,
    ) -> None:
        user = await self._user_service.get_user_by_id(user_id)
        if user is None:
            raise NotFoundException(
                f"User {user_id} not found", code="user_not_found"
            )
        if not self._password_hasher.verify_password(
            old_password, user.password_hash
        ):
            raise _invalid_credentials()

        new_hash = self._password_hasher.hash_password(new_password)
        await self._user_service.change_password_hash(
            user_id=user_id, new_password_hash=new_hash
        )
        await self.flush()
        self._logger.info("password changed: %s", user_id)

    async def verify_password(
        self,
        *,
        user_id: uuid.UUID,
        password: str,
    ) -> bool:
        if not isinstance(user_id, uuid.UUID):
            raise ValidationException(
                "user_id must be a UUID", code="invalid_user_id"
            )
        if not isinstance(password, str):
            return False
        user = await self._user_service.get_user_by_id(user_id)
        if user is None:
            return False
        return self._password_hasher.verify_password(
            password, user.password_hash
        )

    async def logout(self, *, token: str) -> dict[str, bool]:
        self._jwt_manager.verify_token(token, TokenType.ACCESS)
        self._logger.info("user logged out (stateless)")
        return {"logged_out": True}

    async def validate_access_token(self, token: str) -> dict[str, Any]:
        return self._jwt_manager.verify_token(token, TokenType.ACCESS)

    async def validate_refresh_token(self, token: str) -> dict[str, Any]:
        return self._jwt_manager.verify_token(token, TokenType.REFRESH)


    def _build_auth_response(self, user: User) -> dict[str, Any]:
        sub = str(user.id)
        return {
            "user": _public_user_dict(user),
            "access_token": self._jwt_manager.create_access_token(sub=sub),
            "refresh_token": self._jwt_manager.create_refresh_token(sub=sub),
            "token_type": "bearer",
        }
def _invalid_credentials() -> InvalidTokenException:
    return InvalidTokenException(


        "invalid credentials", code="invalid_credentials"
    )


def _parse_sub_as_uuid(payload: dict[str, Any]) -> uuid.UUID:
    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub:
        raise InvalidTokenException(
            "token subject is missing", code="invalid_subject"
        )
    try:
        return uuid.UUID(sub)
    except (TypeError, ValueError) as exc:
        raise InvalidTokenException(
            "token subject is not a valid UUID",
            code="invalid_subject",
        ) from exc


def _public_user_dict(user: User) -> dict[str, Any]:
    return {
        "id": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
        "is_active": user.is_active,
        "is_verified": user.is_verified,
        "created_at": user.created_at,
        "updated_at": user.updated_at,
    }
