"""Authentication HTTP API (v1)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status

from app.api.dependencies import get_current_user, translate_service_errors
from app.api.schemas.auth import (
    ChangePasswordRequest,
    LoginRequest,
    LoginResponse,
    LogoutRequest,
    LogoutResponse,
    MeResponse,
    RefreshTokenRequest,
    RegisterRequest,
    RegisterResponse,
    TokenResponse,
    UserResponse,
)
from app.models.user import User
from app.schemas.response import APIResponse
from app.services.auth_service import AuthService
from app.services.dependencies import get_auth_service
from app.utils.responses import success_response


router = APIRouter(prefix="/auth", tags=["auth"])


# POST /auth/register


@router.post(
    "/register",
    response_model=APIResponse[RegisterResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user",
    description=(
        "Create a new account and return a fresh access + refresh token pair. "
        "The password is hashed by the auth layer; only the public user "
        "projection (no `password_hash`) is returned."
    ),
    responses={
        201: {"description": "User created and authenticated."},
        409: {"description": "Email already exists."},
        422: {"description": "Validation error (password too short, invalid email, ...)."},
    },
)
async def register(
    payload: RegisterRequest,
    auth_service: AuthService = Depends(get_auth_service),
) -> APIResponse[RegisterResponse]:
    async with translate_service_errors():
        result = await auth_service.register_user(
            email=payload.email,
            password=payload.password,
            full_name=payload.full_name,
        )
    return APIResponse[RegisterResponse](
        success=True,
        message="Registration successful.",
        data=RegisterResponse.model_validate(result),
    )


# POST /auth/login


@router.post(
    "/login",
    response_model=APIResponse[LoginResponse],
    status_code=status.HTTP_200_OK,
    summary="Authenticate by email and password",
    description=(
        "Verify credentials and return a fresh access + refresh token pair. "
        "Unknown email and wrong password share the same `invalid_credentials` "
        "code to avoid leaking which side failed."
    ),
    responses={
        200: {"description": "Authenticated."},
        401: {"description": "Invalid credentials."},
        403: {"description": "User is inactive."},
        422: {"description": "Validation error."},
    },
)
async def login(
    payload: LoginRequest,
    auth_service: AuthService = Depends(get_auth_service),
) -> APIResponse[LoginResponse]:
    async with translate_service_errors():
        result = await auth_service.login(
            email=payload.email, password=payload.password
        )
    return APIResponse[LoginResponse](
        success=True,
        message="Login successful.",
        data=LoginResponse.model_validate(result),
    )


# POST /auth/refresh


@router.post(
    "/refresh",
    response_model=APIResponse[TokenResponse],
    status_code=status.HTTP_200_OK,
    summary="Exchange a refresh token for a new access token",
    description=(
        "Mint a new access token from a valid refresh token. A new refresh "
        "token is **not** issued; rotation is a future module."
    ),
    responses={
        200: {"description": "New access token issued."},
        401: {"description": "Invalid or expired refresh token."},
        403: {"description": "User is inactive."},
        422: {"description": "Validation error."},
    },
)
async def refresh(
    payload: RefreshTokenRequest,
    auth_service: AuthService = Depends(get_auth_service),
) -> APIResponse[TokenResponse]:
    async with translate_service_errors():
        result = await auth_service.refresh_access_token(payload.refresh_token)
    return APIResponse[TokenResponse](
        success=True,
        message="Token refreshed.",
        data=TokenResponse.model_validate(result),
    )


# POST /auth/logout


@router.post(
    "/logout",
    response_model=APIResponse[LogoutResponse],
    status_code=status.HTTP_200_OK,
    summary="Logout (stateless)",
    description=(
        "Validate the supplied access token and return success. The subsystem "
        "is stateless JWT; the access token will simply expire. A future "
        "Redis-backed blacklist adds revocation."
    ),
    responses={
        200: {"description": "Logged out."},
        401: {"description": "Invalid or expired token."},
        422: {"description": "Validation error."},
    },
)
async def logout(
    payload: LogoutRequest,
    auth_service: AuthService = Depends(get_auth_service),
) -> APIResponse[LogoutResponse]:
    async with translate_service_errors():
        await auth_service.logout(token=payload.token)
    return APIResponse[LogoutResponse](
        success=True,
        message="Logged out.",
        data=LogoutResponse(logged_out=True),
    )


# POST /auth/change-password


@router.post(
    "/change-password",
    response_model=APIResponse[None],
    status_code=status.HTTP_200_OK,
    summary="Change the authenticated user's password",
    description=(
        "Verify the caller's current password, then replace the stored hash "
        "with a fresh hash of the new password. Requires a valid Bearer token."
    ),
    responses={
        200: {"description": "Password changed."},
        401: {"description": "Missing / invalid token, or wrong current password."},
        403: {"description": "User is inactive."},
        422: {"description": "Validation error (new password too short, ...)."},
    },
)
async def change_password(
    payload: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    auth_service: AuthService = Depends(get_auth_service),
) -> APIResponse[None]:
    async with translate_service_errors():
        await auth_service.change_password(
            user_id=current_user.id,
            old_password=payload.old_password,
            new_password=payload.new_password,
        )
    return success_response(data=None, message="Password changed successfully.")


# GET /auth/me


@router.get(
    "/me",
    response_model=APIResponse[MeResponse],
    status_code=status.HTTP_200_OK,
    summary="Get the authenticated user",
    description="Return the public projection of the user behind the Bearer token.",
    responses={
        200: {"description": "Authenticated user."},
        401: {"description": "Missing / invalid / expired token."},
        403: {"description": "User is inactive."},
    },
)
async def me(
    current_user: User = Depends(get_current_user),
) -> APIResponse[MeResponse]:
    return APIResponse[MeResponse](
        success=True,
        message="Current user retrieved.",
        data=UserResponse.model_validate(current_user),
    )
