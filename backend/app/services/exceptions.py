"""Service-layer exception hierarchy."""

from __future__ import annotations

from app.utils.exceptions import BaseApplicationException


class BaseServiceException(BaseApplicationException):
    pass


class ValidationException(BaseServiceException):
    pass


class NotFoundException(BaseServiceException):
    pass


class ConflictException(BaseServiceException):
    pass


class AuthorizationException(BaseServiceException):
    pass


class ExternalServiceException(BaseServiceException):
    pass


class InfrastructureException(BaseServiceException):
    pass
