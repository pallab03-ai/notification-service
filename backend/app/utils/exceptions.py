"""Application exception hierarchy."""

from __future__ import annotations


class BaseApplicationException(Exception):

    def __init__(self, message: str = "", *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.__class__.__name__

    def __str__(self) -> str:
        return self.message or self.code

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(code={self.code!r}, message={self.message!r})"


class ValidationException(BaseApplicationException):
    pass


class RepositoryException(BaseApplicationException):
    pass


class ServiceException(BaseApplicationException):
    pass


class WorkerException(BaseApplicationException):
    pass


class ConfigurationException(BaseApplicationException):
    pass
