

from __future__ import annotations


class AuthenticationException(Exception):

    def __init__(self, message: str = "", *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.__class__.__name__

    def __str__(self) -> str:
        return self.message or self.code

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}(code={self.code!r}, "
            f"message={self.message!r})"
        )


class InvalidTokenException(AuthenticationException):
    pass


class ExpiredTokenException(InvalidTokenException):
    pass


class InvalidPasswordException(AuthenticationException):
    pass


class ConfigurationException(AuthenticationException):
    pass


__all__ = [
    "AuthenticationException",
    "ConfigurationException",
    "ExpiredTokenException",
    "InvalidPasswordException",
    "InvalidTokenException",
]
